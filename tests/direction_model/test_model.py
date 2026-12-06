from datetime import timedelta

from okx_lab.direction_model.model import FitAudit, fit_fold
from okx_lab.direction_model.splits import CLASS_NAMES, DEV_START, Fold
from okx_lab.signal_dataset.features import FEATURE_ALLOWLIST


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
