import math
from datetime import timedelta

from catboost import CatBoostClassifier

from okx_lab.direction_model.model import MODEL_PARAMS, FitAudit, fit_fold, matrix
from okx_lab.direction_model.splits import CLASS_NAMES, DEV_START, Fold
from okx_lab.signal_dataset.features import FEATURE_ALLOWLIST, FEATURE_ALLOWLIST_V2


def test_fixed_catboost_fit_is_repeatable_and_uses_named_class_order():
    train = []
    for i in range(36):
        time = DEV_START - timedelta(hours=72-i)
        row = dict.fromkeys(FEATURE_ALLOWLIST, float(i % 3))
        row.update(decision_utc=time, label_end_utc=time + timedelta(hours=1),
                   label=CLASS_NAMES[i % 3], label_status="valid")
        train.append(row)
    future = [{**r, "decision_utc": DEV_START + timedelta(hours=i)} for i,r in enumerate(train[:3])]
    fold = Fold("development", DEV_START, DEV_START + timedelta(days=1))
    audit = FitAudit()
    probabilities = fit_fold("BTC-USDT-SWAP", fold, train + future, future, audit)
    again = fit_fold("BTC-USDT-SWAP", fold, train + future, future, FitAudit())
    assert probabilities == again
    assert [max(range(3), key=p.__getitem__) for p in probabilities] == [0, 1, 2]
    assert audit.summary() == {"configurations_attempted": 1, "fits_attempted": 1,
                               "fits_completed": 1, "fits_failed": 0}
    assert audit.fits[0]["resolved_params"]["depth"] == 4
    assert audit.fits[0]["training_class_counts"] == [12, 12, 12]


def test_v2_fit_uses_exact_23_features_in_order_unchanged_seed_and_unchanged_purge(monkeypatch):
    assert dict(MODEL_PARAMS) == {
        "loss_function": "MultiClass",
        "eval_metric": "MultiClass",
        "iterations": 300,
        "depth": 4,
        "learning_rate": 0.03,
        "l2_leaf_reg": 10,
        "boosting_type": "Plain",
        "bootstrap_type": "No",
        "random_strength": 0,
        "random_seed": 20261206,
        "thread_count": 1,
        "task_type": "CPU",
        "nan_mode": "Min",
        "classes_count": 3,
        "use_best_model": False,
        "allow_writing_files": False,
        "verbose": False,
    }

    # Verify matrix() preserves exact 23-column order and maps None -> NaN
    probe_row = {name: float(idx) for idx, name in enumerate(FEATURE_ALLOWLIST_V2)}
    probe_row["funding_rate_zscore_21"] = None
    mat = matrix([probe_row], feature_order=FEATURE_ALLOWLIST_V2)
    assert len(mat) == 1 and len(mat[0]) == 23
    z_idx = FEATURE_ALLOWLIST_V2.index("funding_rate_zscore_21")
    for idx in range(23):
        if idx == z_idx:
            assert math.isnan(mat[0][idx])
        else:
            assert mat[0][idx] == float(idx)

    # Verify CatBoost receives all 23 columns in exact order and unchanged purge counts (25, 28, 32)
    captured_fit_shapes = []
    orig_fit = CatBoostClassifier.fit

    def spy_fit(self, X, y, *args, **kwargs):
        captured_fit_shapes.append((len(X), len(X[0]) if X else 0, list(X[0]) if X else []))
        return orig_fit(self, X, y, *args, **kwargs)

    monkeypatch.setattr(CatBoostClassifier, "fit", spy_fit)

    for horizon, expected_purged in ((1, 25), (4, 28), (8, 32)):
        history = []
        # 72 consecutive hourly rows ending at DEV_START - 1h so purge removes exact 24 + H rows
        for k in range(72, 0, -1):
            dt = DEV_START - timedelta(hours=k)
            cls_idx = k % 3
            row = {name: 0.0 for name in FEATURE_ALLOWLIST_V2}
            # Put class signal exclusively in position 23 (return_spread_24h)
            row["return_spread_24h"] = float(cls_idx - 1)
            row["funding_rate_zscore_21"] = None if k == 70 else float(k)
            row.update(
                decision_utc=dt,
                label_end_utc=dt + timedelta(hours=horizon),
                label=CLASS_NAMES[cls_idx],
                label_status="valid",
            )
            history.append(row)

        pred_rows = []
        for cls_idx in range(3):
            dt = DEV_START + timedelta(hours=cls_idx)
            row = {name: 0.0 for name in FEATURE_ALLOWLIST_V2}
            row["return_spread_24h"] = float(cls_idx - 1)
            row.update(
                decision_utc=dt,
                label_end_utc=dt + timedelta(hours=horizon),
                label=CLASS_NAMES[cls_idx],
                label_status="valid",
            )
            pred_rows.append(row)

        fold = Fold("development", DEV_START, DEV_START + timedelta(days=1))
        audit_v2 = FitAudit()
        probs_v2 = fit_fold(
            "BTC-USDT-SWAP",
            fold,
            history + pred_rows,
            pred_rows,
            audit_v2,
            feature_order=FEATURE_ALLOWLIST_V2,
        )
        assert audit_v2.fits[0]["purged_rows"] == expected_purged
        assert audit_v2.fits[0]["training_rows"] == 72 - expected_purged
        assert audit_v2.fits[0]["resolved_params"]["random_seed"] == 20261206
        assert [max(range(3), key=p.__getitem__) for p in probs_v2] == [0, 1, 2]

    assert all(ncols == 23 for _, ncols, _ in captured_fit_shapes)
