from dataclasses import replace
from decimal import Decimal
from fractions import Fraction

import pytest

from okx_lab.direction_model.splits import DEV_START, GAP, HOLDOUT_START, Fold
from okx_lab.market_data.instruments import INSTRUMENTS
from okx_lab.meta_labeling import model
from okx_lab.meta_labeling.barriers import BARRIERS, BarrierLabel
from okx_lab.meta_labeling.inputs import FEATURE_ORDER, build_development_features, features_at
from okx_lab.meta_labeling.model import (
    DELTAS, MODEL_PARAMS, FitAudit, Opportunity, TrainingRow, build_opportunities,
    fit_fold, label_opportunities, run_development_predictions, take_trade,
)
from okx_lab.signal_dataset.inputs import HOUR, Hour, Inputs

INST = INSTRUMENTS[0]
RULE = "momentum_24h"
BARRIER = "symmetric_24h"
VALUES = {name: float(index + 1) for index, name in enumerate(reversed(FEATURE_ORDER))}
VALUES["realized_volatility_24h"] = 0.0625


def opportunity(stamp, inst=INST):
    return Opportunity(Hour(inst, stamp - HOUR, ohlc=(Decimal(100),) * 4), 1, VALUES)


def training(stamp, end, label, inst=INST):
    reason = "take_profit" if label else "stop_loss"
    return TrainingRow(opportunity(stamp, inst), BarrierLabel(reason, Fraction(100), end))


def history(inst=INST):
    return [
        training(DEV_START - 100 * HOUR, DEV_START - 99 * HOUR, 0, inst),
        training(DEV_START - 90 * HOUR, DEV_START - 89 * HOUR, 1, inst),
        training(DEV_START - 80 * HOUR, DEV_START - 79 * HOUR, 0, inst),
    ]


def synthetic_inputs(size=220):
    start = DEV_START - 180 * HOUR
    hours = {}
    for inst in INSTRUMENTS:
        hours[inst] = tuple(
            Hour(
                inst, start + index * HOUR,
                ohlc=(Decimal(100 + index % 11),) * 4,
                volume_usdt=Decimal(index + 1),
            )
            for index in range(size)
        )
    return Inputs(hours, {inst: () for inst in INSTRUMENTS}, {"manifest.json": "snapshot-pin"}, "mask-pin", {})


def test_one_pass_v2_features_match_point_in_time_oracle_at_fixed_cutoffs():
    inputs = synthetic_inputs()
    table = build_development_features(inputs)
    for index in (3, 26, 168, 179, 192, 215):
        cutoff = inputs.hours[INST][index].decision_utc
        oracle = features_at(inputs, decision_utc=cutoff)
        assert {inst: table[inst][cutoff] for inst in INSTRUMENTS} == oracle
        assert tuple(oracle[INST]) == FEATURE_ORDER


def test_one_pass_rejects_post_wall_bars_instead_of_computing_their_features():
    inputs = synthetic_inputs()
    later = Hour(INST, HOLDOUT_START, ohlc=(Decimal(100),) * 4)
    inputs = replace(inputs, hours={**inputs.hours, INST: (*inputs.hours[INST], later)})
    with pytest.raises(ValueError, match="development wall"):
        build_development_features(inputs)


class Classifier:
    classes_ = (1, 0)

    def __init__(self, **params):
        assert params == dict(MODEL_PARAMS)

    def fit(self, matrix, labels):
        assert matrix == [[VALUES[name] for name in FEATURE_ORDER]] * len(labels)
        assert set(labels) == {0, 1}

    def predict_proba(self, matrix, *, thread_count):
        assert thread_count == 1
        assert matrix == [[VALUES[name] for name in FEATURE_ORDER]] * len(matrix)
        return [(0.625, 0.375)] * len(matrix)

    def get_all_params(self):
        return dict(MODEL_PARAMS)


def test_fixed_binary_parameters_feature_order_and_reversed_class_mapping(monkeypatch):
    monkeypatch.setattr(model, "CatBoostClassifier", Classifier)
    assert dict(MODEL_PARAMS) == {
        "loss_function": "Logloss", "eval_metric": "Logloss", "iterations": 300, "depth": 4,
        "learning_rate": 0.03, "l2_leaf_reg": 10, "boosting_type": "Plain",
        "bootstrap_type": "No", "random_strength": 0, "random_seed": 20261206, "thread_count": 1,
        "task_type": "CPU", "nan_mode": "Min", "use_best_model": False,
        "allow_writing_files": False, "verbose": False,
    }
    audit = FitAudit()
    fold = Fold("development", DEV_START, DEV_START + HOUR)
    prediction, = fit_fold(RULE, BARRIER, INST, fold, history(), [opportunity(DEV_START)], audit)
    assert prediction.probability == 0.625
    assert prediction.base_rate == Fraction(1, 3)
    assert audit.fits[0]["b"] == {"numerator": 1, "denominator": 3}
    assert audit.fits[0]["n_train"] == 3
    assert audit.fits[0]["n_tp"] == 1
    assert not hasattr(prediction, "label")
    assert not hasattr(prediction, "exit")


def test_actual_24h_exit_at_embargo_boundary_is_purged_and_fold_decision_excluded(monkeypatch):
    monkeypatch.setattr(model, "CatBoostClassifier", Classifier)
    boundary = DEV_START - GAP
    entry = opportunity(boundary - 24 * HOUR)
    markets = [Hour(INST, entry.entry.decision_utc + i * HOUR, ohlc=(Decimal(100),) * 4) for i in range(24)]
    row, = label_opportunities([entry], markets, BARRIERS[BARRIER], phase_end_utc=DEV_START)
    assert row.exit.label_end_utc == boundary
    future_decision = training(DEV_START, DEV_START + HOUR, 1)
    audit = FitAudit()
    fold = Fold("development", DEV_START, DEV_START + HOUR)
    fit_fold(RULE, BARRIER, INST, fold, [*history(), row, future_decision], [], audit)
    assert audit.fits[0]["purged_rows"] == 1
    assert audit.fits[0]["n_train"] == 3


def test_missing_class_records_failed_fit_and_blocks_publication():
    audit = FitAudit()
    fold = Fold("development", DEV_START, DEV_START + HOUR)
    with pytest.raises(ValueError, match="both binary classes"):
        fit_fold(RULE, BARRIER, INST, fold, history()[:1], [], audit)
    assert audit.fits[0]["status"] == "failed"
    assert audit.fits[0]["n_tp"] == 0


def test_real_catboost_binary_fit_on_synthetic_rows():
    rows = []
    for index in range(12):
        start = DEV_START - (60 - index) * HOUR
        row = training(start, start + HOUR, index % 2)
        features = {**VALUES, "return_1h": float(index), "return_24h": float(index % 2)}
        rows.append(replace(row, opportunity=replace(row.opportunity, features=features)))
    fold = Fold("development", DEV_START, DEV_START + HOUR)
    audit = FitAudit()
    prediction, = fit_fold(RULE, BARRIER, INST, fold, rows, [opportunity(DEV_START)], audit)
    assert 0 < prediction.probability < 1
    assert prediction.base_rate == Fraction(1, 2)
    assert audit.fits[0]["resolved_params"]["loss_function"] == "Logloss"


def test_exact_relative_cutoff_includes_equality_and_rejects_above_one():
    assert DELTAS == (Decimal("0.00"), Decimal("0.05"), Decimal("0.10"))
    assert take_trade(0.5, Fraction(9, 20), Decimal("0.05"))
    assert not take_trade(0.49999999999999994, Fraction(9, 20), Decimal("0.05"))
    assert take_trade(1.0, Fraction(9, 10), Decimal("0.10"))
    assert not take_trade(1.0, Fraction(19, 20), Decimal("0.10"))


def test_overlapping_opportunities_all_get_labels_before_any_position_book():
    inputs = synthetic_inputs()
    opportunities = build_opportunities(inputs.hours[INST], build_development_features(inputs)[INST],
                                        RULE, BARRIERS[BARRIER], phase_end_utc=HOLDOUT_START)
    entries = [opportunity(DEV_START + index * HOUR) for index in range(2)]
    assert opportunities
    bars = [Hour(INST, DEV_START + index * HOUR, ohlc=(Decimal(100),) * 4) for index in range(25)]
    labels = label_opportunities(entries, bars, BARRIERS[BARRIER], phase_end_utc=DEV_START + 25 * HOUR)
    assert [row.opportunity.entry for row in labels] == [item.entry for item in entries]
    assert labels[0].exit.label_end_utc > labels[1].opportunity.entry.decision_utc


def test_development_manifest_records_provenance_and_no_holdout_predictions(monkeypatch):
    monkeypatch.setattr(model, "CatBoostClassifier", Classifier)
    monkeypatch.setattr(model, "build_opportunities", lambda hours, *args, **kwargs: [
        *[row.opportunity for row in history(hours[0].inst_id)], opportunity(DEV_START, hours[0].inst_id),
    ])
    monkeypatch.setattr(model, "label_opportunities", lambda rows, *args, **kwargs: history(rows[0].entry.inst_id))
    end = DEV_START + 26 * HOUR
    result = run_development_predictions(
        synthetic_inputs(), code_revision="code-pin", spec_revision="spec-pin", phase_end_utc=end,
    )
    assert result.manifest["code_revision"] == "code-pin"
    assert result.manifest["spec_revision"] == "spec-pin"
    assert result.manifest["input_file_sha256"] == {"manifest.json": "snapshot-pin"}
    assert result.manifest["outage_list_canonical_sha256"] == "mask-pin"
    assert result.manifest["feature_order"] == list(FEATURE_ORDER)
    assert len(result.manifest["fits"]) == 8
    assert all(fit["phase"] == "development" for fit in result.manifest["fits"])
    assert set(result.predictions) == {(rule, barrier) for rule in ("momentum_24h", "momentum_168h")
                                       for barrier in BARRIERS}
    with pytest.raises(ValueError, match="development wall"):
        run_development_predictions(synthetic_inputs(), code_revision="x", spec_revision="y",
                                    phase_end_utc=HOLDOUT_START + HOUR)
