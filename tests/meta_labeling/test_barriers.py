from datetime import UTC, datetime
from decimal import Decimal
from fractions import Fraction

import pytest

from okx_lab.meta_labeling.barriers import BARRIERS, resolve_label
from okx_lab.signal_dataset.inputs import HOUR, Hour

ENTRY = datetime(2024, 3, 1, tzinfo=UTC)
INST = "BTC-USDT-SWAP"
VOLATILITY = 0.0625


def bar(index, prices="100 101 99 100", *, masked=False):
    ohlc = None if prices is None else tuple(Decimal(value) for value in prices.split())
    return Hour(INST, ENTRY + index * HOUR, masked=masked, ohlc=ohlc)


def resolve(side, bars, *, wall=ENTRY + 24 * HOUR, barrier="symmetric_8h", volatility=VOLATILITY,
            entry=None):
    return resolve_label(
        entry=bar(-1) if entry is None else entry,
        side=side,
        volatility=volatility,
        barrier=BARRIERS[barrier],
        hours={hour.bar_open_utc: hour for hour in bars},
        phase_end_utc=wall,
    )


def assert_exit(result, reason, price, end_hour, label):
    assert result.exit_reason == reason
    assert result.exit_price == Fraction(price)
    assert result.label_end_utc == ENTRY + end_hour * HOUR
    assert result.label == label


def test_registered_barrier_distances_and_deadlines():
    assert {key: (config.take_profit_multiple, config.stop_loss_multiple, config.max_hold) for key, config
            in BARRIERS.items()} == {"symmetric_8h": (2, 2, 8 * HOUR), "symmetric_24h": (2, 2, 24 * HOUR)}


@pytest.mark.parametrize(("side", "prices", "reason", "price", "label"), [
    (1, "100 112.5 99 110", "take_profit", "112.5", 1),
    (1, "100 101 87.5 95", "stop_loss", "87.5", 0),
    (-1, "100 101 87.5 95", "take_profit", "87.5", 1),
    (-1, "100 112.5 99 110", "stop_loss", "112.5", 0),
])
def test_long_and_short_barrier_equality_counts_as_touch(side, prices, reason, price, label):
    assert_exit(resolve(side, [bar(0, prices)]), reason, price, 1, label)


@pytest.mark.parametrize(("side", "price"), [(1, "87.5"), (-1, "112.5")])
def test_double_touch_uses_stop_first_for_both_sides(side, price):
    assert_exit(resolve(side, [bar(0, "100 113 87 100")]), "stop_loss", price, 1, 0)


@pytest.mark.parametrize(("side", "prices", "price"), [
    (1, "85 100 80 90", "85"),
    (-1, "116 120 105 110", "116"),
])
def test_stop_fills_at_adverse_gap_open(side, prices, price):
    assert_exit(resolve(side, [bar(0, prices)]), "stop_loss", price, 1, 0)


@pytest.mark.parametrize(("side", "prices", "price"), [
    (1, "115 120 110 116", "112.5"),
    (-1, "85 90 80 84", "87.5"),
])
def test_take_profit_has_no_favorable_gap_credit(side, prices, price):
    assert_exit(resolve(side, [bar(0, prices)]), "take_profit", price, 1, 1)


def test_barriers_use_exact_stored_float_rational():
    result = resolve(1, [bar(0, "100 121 99 115")], volatility=0.1)
    assert result.exit_price == 100 * (1 + 2 * Fraction(0.1))
    assert result.exit_price != 120


@pytest.mark.parametrize(("last_bar", "reason", "price", "label"), [
    ("100 115 99 102", "take_profit", "112.5", 1),
    ("100 110 84 102", "stop_loss", "87.5", 0),
    ("100 105 99 104", "time_limit", "104", 0),
])
def test_deadline_checks_barriers_before_time_exit_and_allows_wall_equality(last_bar, reason, price, label):
    bars = [*(bar(index) for index in range(7)), bar(7, last_bar)]
    assert_exit(resolve(1, bars, wall=ENTRY + 8 * HOUR), reason, price, 8, label)


def test_masked_bar_skips_apparent_touch_before_unmasked_take_profit():
    bars = [bar(0, "100 130 70 100", masked=True), bar(1, "100 113 99 111")]
    assert_exit(resolve(1, bars), "take_profit", "112.5", 2, 1)


def test_masked_deadline_extends_to_first_available_close_without_barrier_checks():
    bars = [*(bar(index) for index in range(7)), bar(7, None, masked=True),
            bar(8, None, masked=True), bar(9, "100 130 70 104")]
    assert_exit(
        resolve(1, bars, wall=ENTRY + 10 * HOUR),
        "time_limit_halt_extended", "104", 10, 0,
    )


def test_scheduled_deadline_beyond_wall_skips_even_when_first_bar_would_hit():
    assert resolve(1, [bar(0, "100 130 99 120")], wall=ENTRY + 7 * HOUR) is None


def test_halt_cannot_extend_an_exit_past_the_wall():
    bars = [*(bar(index) for index in range(7)), bar(7, None, masked=True), bar(8)]
    with pytest.raises(ValueError, match="phase wall"):
        resolve(1, bars, wall=ENTRY + 8 * HOUR)


@pytest.mark.parametrize("bars", [[], [bar(0, None)]])
def test_missing_unmasked_bar_fails_validation(bars):
    with pytest.raises(ValueError, match="Missing unmasked bar"):
        resolve(1, bars)


@pytest.mark.parametrize(
    "volatility", [None, 0.0, -0.1, 0.5, float("inf"), float("nan")],
    ids=["missing", "exclusive-zero", "negative", "exclusive-half", "infinite", "nan"],
)
def test_unavailable_volatility_abstains_before_forward_lookup(volatility):
    assert resolve(1, [], volatility=volatility) is None


def test_masked_entry_abstains_before_forward_lookup():
    assert resolve(1, [], entry=bar(-1, masked=True)) is None


@pytest.mark.parametrize("side", [0, 2, -2])
def test_invalid_primary_side_raises(side):
    with pytest.raises(ValueError, match="Primary side"):
        resolve(side, [])


def test_longer_registered_deadline_stays_open_after_the_eight_hour_limit():
    bars = [*(bar(index) for index in range(8)), bar(8, "100 113 99 111")]
    assert_exit(resolve(1, bars, barrier="symmetric_24h"), "take_profit", "112.5", 9, 1)
