from dataclasses import replace
from decimal import Decimal

import pytest

from okx_lab.signal_dataset.features import same_swap_features
from okx_lab.signal_dataset.inputs import HOUR, INSTRUMENTS
from okx_lab.signal_dataset.labels import build_labels, classify_return
from test_features import make_hours


@pytest.mark.parametrize(("exit_price", "expected"), [
    ("100.1399999", "no_trade"), ("100.14", "no_trade"), ("100.1400001", "long"),
    ("99.8600001", "no_trade"), ("99.86", "no_trade"), ("99.8599999", "short"),
])
def test_exact_round_trip_boundaries(exit_price, expected):
    assert classify_return(Decimal(100), Decimal(exit_price)) == expected


@pytest.mark.parametrize("inst", INSTRUMENTS)
def test_december_18_horizon_mask_and_terminal(inst):
    hours = make_hours(inst)
    hours[8] = replace(hours[8], masked=True)
    start = hours[7]
    one = build_labels(hours, 1, hours[-1].decision_utc)
    four = build_labels(hours, 4, hours[-1].decision_utc)
    assert start.bar_open_utc.hour == 7
    assert one[start.bar_open_utc].status == "masked"
    assert one[start.bar_open_utc].label is None
    assert one[start.bar_open_utc].forward_return is None
    assert one[start.bar_open_utc].label_end_utc == start.decision_utc + HOUR
    assert four[start.bar_open_utc].label_end_utc == start.decision_utc + 4 * HOUR
    assert four[start.bar_open_utc].status == "masked"
    assert one[hours[-1].bar_open_utc].status == "window_end"
    assert one[hours[0].bar_open_utc].label == "no_trade"
    missing = build_labels(hours[:8] + hours[9:], 1, hours[-1].decision_utc)
    assert missing[start.bar_open_utc].status == "missing_input"


def test_future_close_changes_label_without_changing_current_features():
    hours = make_hours()
    row = hours[0]
    original = build_labels(hours, 1, hours[-1].decision_utc)[row.bar_open_utc]
    features = same_swap_features(hours, [])[row.decision_utc]
    hours[1] = replace(hours[1], ohlc=(Decimal(100), Decimal(110), Decimal(99), Decimal(110)))
    revised = build_labels(hours, 1, hours[-1].decision_utc)[row.bar_open_utc]
    assert (original.label, revised.label) == ("no_trade", "long")
    assert same_swap_features(hours, [])[row.decision_utc] == features


@pytest.mark.parametrize("horizon", [0, -1, 1.5, True])
def test_horizon_must_be_a_positive_whole_hour(horizon):
    hours = make_hours()
    with pytest.raises(ValueError, match="positive whole"):
        build_labels(hours, horizon, hours[-1].decision_utc)
