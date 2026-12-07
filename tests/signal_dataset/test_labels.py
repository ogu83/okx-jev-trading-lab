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


@pytest.mark.parametrize("inst", INSTRUMENTS)
@pytest.mark.parametrize(("horizon", "expected_masked", "expected_window_end"), [
    (1, 12, 1),
    (4, 15, 4),
    (8, 19, 8),
])
def test_generalized_december_18_mask_and_window_end_counts(inst, horizon, expected_masked, expected_window_end):
    from datetime import UTC, datetime
    from okx_lab.signal_dataset.inputs import Hour

    origin = datetime(2022, 12, 18, 0, tzinfo=UTC)
    hours = []
    for idx in range(40):
        price = Decimal(1000) + Decimal(5 * idx)
        hours.append(Hour(inst, origin + idx * HOUR, masked=(8 <= idx <= 18), ohlc=(price,) * 4))
    window_end = hours[-1].decision_utc
    targets = build_labels(hours, horizon, window_end)

    expected_masked_indices = set(range(8 - horizon, 19))
    expected_window_end_indices = set(range(len(hours) - horizon, len(hours)))
    for idx, bar in enumerate(hours):
        target = targets[bar.bar_open_utc]
        assert target.label_end_utc == bar.decision_utc + horizon * HOUR
        if idx in expected_masked_indices:
            assert (target.status, target.label, target.forward_return) == ("masked", None, None)
        elif idx in expected_window_end_indices:
            assert (target.status, target.label, target.forward_return) == ("window_end", None, None)
        else:
            future_close = hours[idx + horizon].ohlc[3]
            entry_close = bar.ohlc[3]
            assert target.status == "valid"
            assert target.label == "long"
            assert target.forward_return == (future_close - entry_close) / entry_close

    assert sum(t.status == "masked" for t in targets.values()) == expected_masked
    assert sum(t.status == "window_end" for t in targets.values()) == expected_window_end


@pytest.mark.parametrize("horizon", [4, 8])
def test_any_masked_intermediate_bar_nulls_multi_hour_label(horizon):
    base_hours = make_hours()
    for offset in range(1, horizon + 1):
        hours = list(base_hours)
        hours[offset] = replace(hours[offset], masked=True)
        target = build_labels(hours, horizon, hours[-1].decision_utc)[hours[0].bar_open_utc]
        assert (target.status, target.label, target.forward_return) == ("masked", None, None)
        assert same_swap_features(hours, [], decision_utc=hours[0].decision_utc) == same_swap_features(
            base_hours, [], decision_utc=hours[0].decision_utc
        )
