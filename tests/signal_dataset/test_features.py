from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from okx_lab.signal_dataset.features import (
    FEATURE_ALLOWLIST,
    FEATURE_ALLOWLIST_V2,
    V2_NEW_FEATURES,
    build_features,
    same_swap_features,
)
from okx_lab.signal_dataset.inputs import Funding, HOUR, INSTRUMENTS, Hour, Inputs


def make_hours(inst="BTC-USDT-SWAP", count=27, start=datetime(2022, 12, 18, tzinfo=UTC)):
    return [Hour(inst, start + i * HOUR, ohlc=(Decimal(100), Decimal(101), Decimal(99), Decimal(100)),
                 volume_usdt=Decimal(10)) for i in range(count)]


def test_rolling_ratios_use_previous_hours_and_propagate_nulls():
    hours = make_hours()
    hours[24] = replace(hours[24], volume_usdt=Decimal(20),
                        ohlc=(Decimal(100), Decimal(104), Decimal(98), Decimal(100)))
    now = hours[24].decision_utc
    result = same_swap_features(hours, [])[now]
    assert result["volume_ratio_24h"] == 2
    assert result["range_ratio_24h"] == 3
    assert result["realized_volatility_24h"] == 0
    assert same_swap_features(hours, [])[hours[23].decision_utc]["volume_ratio_24h"] is None
    for broken in (hours[:10]+hours[11:], [replace(x, volume_usdt=Decimal(0)) if i < 24 else x
                                          for i,x in enumerate(hours)]):
        assert same_swap_features(broken, [])[now]["volume_ratio_24h"] is None
    hours[10] = replace(hours[10], masked=True)
    result = same_swap_features(hours, [])[now]
    assert result["return_24h"] is None
    assert result["range_ratio_24h"] is None
    assert result["return_1h"] == 0
    assert all(v is None for v in same_swap_features(hours, [])[hours[10].decision_utc].values())


def test_actual_settlement_must_precede_decision_and_future_changes_do_not_leak():
    hours = make_hours()
    decision = hours[18].decision_utc
    delayed = Funding(decision - timedelta(minutes=6), Decimal("0.001"))
    exact = Funding(decision, Decimal("0.003"))
    result = same_swap_features(hours, [exact, delayed])
    assert result[hours[17].decision_utc]["last_realized_funding_rate"] is None
    assert result[decision]["last_realized_funding_rate"] == 0.001
    assert result[decision + HOUR]["last_realized_funding_rate"] == 0.003
    hours[19] = replace(hours[19], volume_usdt=Decimal(999))
    assert same_swap_features(hours, [delayed, replace(exact, realized_rate=Decimal(9))])[decision] == result[decision]


def _hand_computed_v2_inputs():
    start = datetime(2022, 3, 1, tzinfo=UTC)
    # Build 170 BTC bars (indices 0..169) so t = 168 has exact rational returns, range position, and volatilities:
    # - 144 early 1h returns (s = 1..144): 72 of 0, 36 of +0.01, 36 of -0.01 -> sum(r^2) = 72 * 0.0001 = 0.0072
    # - 24 late 1h returns (s = 145..168): 12 of +0.02, 12 of -0.02 -> mean = 0, vol_24h = 0.02, sum(r^2) = 0.0096
    # - All 168 returns (s = 1..168): mean = 0, sum(r^2) = 0.0168, variance = 0.0168 / 168 = 0.0001 -> vol_168h = 0.01
    btc_returns = (
        [Decimal("0")] * 72
        + [Decimal("0.01"), Decimal("-0.01")] * 36
        + [Decimal("0.02"), Decimal("-0.02")] * 12
        + [Decimal("0.05")]  # future bar i = 169 (must never leak into t = 168)
    )
    assert len(btc_returns) == 169
    closes = [Decimal("100")]
    for r in btc_returns:
        closes.append(closes[-1] * (Decimal("1") + r))

    btc_hours = []
    for i, c in enumerate(closes):
        if i == 0:
            # Extreme high/low at t - 168 (outside the 168-bar window t - 167 .. t for t = 168)
            high, low = Decimal("999"), Decimal("1")
        elif i == 50:
            high, low = Decimal("120"), Decimal("70")
        elif i == 168:
            # Force close[168] high/low within [70, 120] without altering close[168]
            high, low = c + Decimal("1"), c - Decimal("1")
        else:
            high, low = Decimal("110"), Decimal("80")
        btc_hours.append(
            Hour("BTC-USDT-SWAP", start + i * HOUR, ohlc=(c, high, low, c), volume_usdt=Decimal("100"))
        )

    # Peer ETH bars: set exact 4h and 24h returns at t = 168
    eth_hours = []
    for i in range(170):
        if i == 144:  # t - 24
            ec = Decimal("250")
        elif i == 164:  # t - 4
            ec = Decimal("200")
        elif i == 168:  # t
            ec = Decimal("210")
        else:
            ec = Decimal("205")
        eth_hours.append(
            Hour("ETH-USDT-SWAP", start + i * HOUR, ohlc=(ec, ec + Decimal("2"), ec - Decimal("2"), ec), volume_usdt=Decimal("50"))
        )

    # 21 realized settlements strictly before btc_hours[168].decision_utc:
    # Deviations around mu = 0.0002: 15 of 0, 2 of -0.0007, 1 of +0.0014, and last 3 [+0.0001, -0.0005, +0.0004]
    # Sum of devs = 0 -> mean_21 = 0.0002; sum(dev^2) = 336e-8 -> variance = 16e-8 -> pstdev_21 = 0.0004
    # Last 3 rates = [0.0003, -0.0003, 0.0006] -> mean_3 = 0.0002, change_1 = +0.0009, zscore_21 = (0.0006 - 0.0002) / 0.0004 = 1.0
    rates_21 = (
        [Decimal("0.0002")] * 15
        + [Decimal("-0.0005"), Decimal("-0.0005"), Decimal("0.0016")]
        + [Decimal("0.0003"), Decimal("-0.0003"), Decimal("0.0006")]
    )
    assert len(rates_21) == 21
    decision_168 = btc_hours[168].decision_utc
    btc_funding = [
        Funding(start + (8 * idx) * HOUR, rate) for idx, rate in enumerate(rates_21)
    ]
    assert btc_funding[-1].settlement_time < decision_168
    # Add one settlement at exact decision_utc and one after (neither may be visible at decision_168)
    btc_funding.append(Funding(decision_168, Decimal("0.0500")))
    btc_funding.append(Funding(decision_168 + 8 * HOUR, Decimal("-0.0500")))

    eth_funding = [Funding(start + (8 * idx) * HOUR, Decimal("0.0001")) for idx in range(21)]
    inputs = Inputs(
        hours={"BTC-USDT-SWAP": tuple(btc_hours), "ETH-USDT-SWAP": tuple(eth_hours)},
        funding={"BTC-USDT-SWAP": tuple(btc_funding), "ETH-USDT-SWAP": tuple(eth_funding)},
        input_file_sha256={},
        outage_list_canonical_sha256="",
        missing_quote_hours={"BTC-USDT-SWAP": (), "ETH-USDT-SWAP": ()},
    )
    return inputs, closes, decision_168


def test_v2_new_features_match_hand_computed_values_and_preserve_order():
    assert len(FEATURE_ALLOWLIST) == 12
    assert len(V2_NEW_FEATURES) == 11
    assert FEATURE_ALLOWLIST_V2[:12] == FEATURE_ALLOWLIST
    assert FEATURE_ALLOWLIST_V2[12:] == (
        "funding_rate_mean_3",
        "funding_rate_mean_21",
        "funding_rate_change_1",
        "funding_rate_zscore_21",
        "return_72h",
        "return_168h",
        "close_position_168h",
        "realized_volatility_168h",
        "volatility_ratio_24h_168h",
        "other_swap_return_4h",
        "return_spread_24h",
    )
    assert len(FEATURE_ALLOWLIST_V2) == 23

    inputs, closes, decision = _hand_computed_v2_inputs()
    built = build_features(inputs, schema_version=2)
    btc = built["BTC-USDT-SWAP"][decision]
    eth = built["ETH-USDT-SWAP"][decision]
    assert tuple(btc.keys()) == FEATURE_ALLOWLIST_V2

    # 1. Funding dynamics (exact hand-computed values)
    assert btc["last_realized_funding_rate"] == pytest.approx(0.0006, abs=1e-15)
    assert btc["funding_rate_mean_3"] == pytest.approx(0.0002, abs=1e-15)
    assert btc["funding_rate_mean_21"] == pytest.approx(0.0002, abs=1e-15)
    assert btc["funding_rate_change_1"] == pytest.approx(0.0009, abs=1e-15)
    assert btc["funding_rate_zscore_21"] == pytest.approx(1.0, abs=1e-15)

    # 2. Longer trend and 168-bar high-low range position (excluding bar i = 0 at t - 168)
    expected_ret_72 = float(closes[168] / closes[96] - 1)
    expected_ret_168 = float(closes[168] / closes[0] - 1)
    expected_pos_168 = float((closes[168] - Decimal("70")) / (Decimal("120") - Decimal("70")))
    assert btc["return_72h"] == expected_ret_72
    assert btc["return_168h"] == expected_ret_168
    assert btc["close_position_168h"] == expected_pos_168

    # 3. Volatility regime (exact 0.02 / 0.01 = 2.0)
    assert btc["realized_volatility_24h"] == pytest.approx(0.02, abs=1e-15)
    assert btc["realized_volatility_168h"] == pytest.approx(0.01, abs=1e-15)
    assert btc["volatility_ratio_24h_168h"] == pytest.approx(2.0, abs=1e-15)
    assert btc["volatility_ratio_24h_168h"] == btc["realized_volatility_24h"] / btc["realized_volatility_168h"]

    # 4. Cross-asset 4h peer return and 24h return spread
    assert btc["other_swap_return_4h"] == pytest.approx(0.05, abs=1e-15)  # 210 / 200 - 1
    assert eth["other_swap_return_24h"] == btc["return_24h"]
    assert btc["other_swap_return_24h"] == pytest.approx(-0.16, abs=1e-15)  # 210 / 250 - 1
    assert btc["return_spread_24h"] == btc["return_24h"] - btc["other_swap_return_24h"]
    assert eth["return_spread_24h"] == eth["return_24h"] - eth["other_swap_return_24h"]
    assert btc["return_spread_24h"] == pytest.approx(-eth["return_spread_24h"], abs=1e-15)


def test_v2_point_in_time_perturbation_and_delayed_december_18_settlement_visibility():
    inputs, _, decision = _hand_computed_v2_inputs()
    baseline = build_features(inputs, schema_version=2)

    # Perturb candles opening at or after decision_utc (i = 169) and funding with settlement_time >= decision_utc
    perturbed_hours = {}
    for inst in INSTRUMENTS:
        bars = list(inputs.hours[inst])
        bars[169] = replace(
            bars[169],
            ohlc=(Decimal("9999"), Decimal("19999"), Decimal("1"), Decimal("12345")),
            volume_usdt=Decimal("9999999"),
        )
        perturbed_hours[inst] = tuple(bars)

    perturbed_funding = {}
    for inst in INSTRUMENTS:
        evs = [
            replace(ev, realized_rate=Decimal("0.9999")) if ev.settlement_time >= decision else ev
            for ev in inputs.funding[inst]
        ]
        perturbed_funding[inst] = tuple(evs)

    perturbed = build_features(
        replace(inputs, hours=perturbed_hours, funding=perturbed_funding),
        schema_version=2,
    )
    for inst in INSTRUMENTS:
        assert perturbed[inst][decision] == baseline[inst][decision]

    # Verify delayed 2022-12-18 18:54:00Z settlement visibility strictly after actual settlement_time
    halt_day = datetime(2022, 12, 18, tzinfo=UTC)
    probe_start = halt_day - 200 * HOUR
    probe_hours = [
        Hour("BTC-USDT-SWAP", probe_start + i * HOUR, ohlc=(Decimal("100"), Decimal("102"), Decimal("98"), Decimal("100")), volume_usdt=Decimal("10"))
        for i in range(230)
    ]
    base_events = [Funding(probe_start + (8 * k) * HOUR, Decimal("0.0001")) for k in range(25)]
    # Remove any auto-generated event after 2022-12-18 08:01Z and insert the exact Dec 18 schedule exception
    pre_halt_events = [ev for ev in base_events if ev.settlement_time <= datetime(2022, 12, 18, 8, 1, tzinfo=UTC)]
    delayed_1854 = Funding(datetime(2022, 12, 18, 18, 54, tzinfo=UTC), Decimal("-0.0005"))
    exact_2000 = Funding(datetime(2022, 12, 18, 20, 0, tzinfo=UTC), Decimal("0.0020"))
    events = [*pre_halt_events, delayed_1854, exact_2000]

    out = same_swap_features(probe_hours, events, schema_version=2)
    at_1800 = out[datetime(2022, 12, 18, 18, 0, tzinfo=UTC)]
    at_1900 = out[datetime(2022, 12, 18, 19, 0, tzinfo=UTC)]
    at_2000 = out[datetime(2022, 12, 18, 20, 0, tzinfo=UTC)]
    at_2100 = out[datetime(2022, 12, 18, 21, 0, tzinfo=UTC)]

    # Scheduled was 16:00Z, but actual was 18:54Z -> invisible at 17:00Z and 18:00Z, visible at 19:00Z and 20:00Z
    assert at_1800["last_realized_funding_rate"] == pytest.approx(0.0001)
    assert at_1800["funding_rate_change_1"] == pytest.approx(0.0)
    assert at_1900["last_realized_funding_rate"] == pytest.approx(-0.0005)
    assert at_1900["funding_rate_change_1"] == pytest.approx(-0.0006)
    # Event at exact 20:00Z is excluded at decision_utc == 20:00Z and becomes visible at 21:00Z
    assert at_2000["last_realized_funding_rate"] == pytest.approx(-0.0005)
    assert at_2100["last_realized_funding_rate"] == pytest.approx(0.0020)
    assert at_2100["funding_rate_change_1"] == pytest.approx(0.0025)


def test_v2_zero_denominators_and_exact_warmup_and_post_halt_null_counts():
    # 1. Zero-denominator fixture: flat OHLC (high == low == close == 100) and 21 equal funding rates (0.0001)
    start = datetime(2022, 3, 1, tzinfo=UTC)
    flat_hours = [
        Hour("BTC-USDT-SWAP", start + i * HOUR, ohlc=(Decimal("100"), Decimal("100"), Decimal("100"), Decimal("100")), volume_usdt=Decimal("10"))
        for i in range(170)
    ]
    equal_funding = [Funding(start + (8 * k) * HOUR, Decimal("0.0001")) for k in range(21)]
    flat_out = same_swap_features(flat_hours, equal_funding, schema_version=2)[flat_hours[168].decision_utc]
    assert flat_out["funding_rate_mean_21"] == pytest.approx(0.0001)
    assert flat_out["funding_rate_zscore_21"] is None
    assert flat_out["close_position_168h"] is None
    assert flat_out["realized_volatility_24h"] == 0.0
    assert flat_out["realized_volatility_168h"] == 0.0
    assert flat_out["volatility_ratio_24h_168h"] is None

    # 2. Training-pool start warm-up counts + Dec 2022 11-hour halt warm-up counts
    # Window of 560 hours:
    # - Start at 2022-03-01 00:00Z (unmasked for first 240 hours -> checks exact start warm-up counts)
    # - 11 masked halt hours at indices 250..260 (analogous to 2022-12-18 08:00..18:00Z), followed by 299 unmasked hours
    total_hours = 560
    masked_indices = set(range(250, 261))
    assert len(masked_indices) == 11

    hours_by_inst = {}
    funding_by_inst = {}
    for inst in INSTRUMENTS:
        bars = []
        for i in range(total_hours):
            c = Decimal(1000 + (i % 7) * 3 + (1 if inst == "BTC-USDT-SWAP" else 2))
            bars.append(
                Hour(
                    inst,
                    start + i * HOUR,
                    masked=(i in masked_indices),
                    ohlc=(c, c + Decimal("5"), c - Decimal("4"), c),
                    volume_usdt=Decimal(100 + i),
                )
            )
        hours_by_inst[inst] = tuple(bars)
        # 8-hour funding schedule starting at 2022-03-01 00:00Z with varying rates so pstdev > 0
        funding_by_inst[inst] = tuple(
            Funding(start + (8 * k) * HOUR, Decimal("0.0001") * Decimal((k % 5) - 2))
            for k in range(total_hours // 8)
        )

    inputs = Inputs(hours_by_inst, funding_by_inst, {}, "", dict.fromkeys(INSTRUMENTS, ()))
    built = build_features(inputs, schema_version=2)

    expected_start_warmup = {
        "return_1h": 1,
        "return_4h": 4,
        "return_24h": 24,
        "range_fraction_1h": 0,
        "realized_volatility_24h": 24,
        "volume_ratio_24h": 24,
        "range_ratio_24h": 24,
        "last_realized_funding_rate": 0,
        "other_swap_return_1h": 1,
        "other_swap_return_24h": 24,
        "hour_of_day_utc": 0,
        "day_of_week_utc": 0,
        "funding_rate_mean_3": 16,
        "funding_rate_mean_21": 160,
        "funding_rate_change_1": 8,
        "funding_rate_zscore_21": 160,
        "return_72h": 72,
        "return_168h": 168,
        "close_position_168h": 167,
        "realized_volatility_168h": 168,
        "volatility_ratio_24h_168h": 168,
        "other_swap_return_4h": 4,
        "return_spread_24h": 24,
    }
    expected_post_halt_warmup = {
        **expected_start_warmup,
        "funding_rate_mean_3": 0,
        "funding_rate_mean_21": 0,
        "funding_rate_change_1": 0,
        "funding_rate_zscore_21": 0,
    }

    for inst in INSTRUMENTS:
        bars = hours_by_inst[inst]
        # Pre-halt slice [0..249]
        pre_halt_rows = [built[inst][bars[i].decision_utc] for i in range(250)]
        # Masked slice [250..260]
        masked_rows = [built[inst][bars[i].decision_utc] for i in range(250, 261)]
        # Unmasked post-halt slice [261..559]
        post_halt_rows = [built[inst][bars[i].decision_utc] for i in range(261, total_hours)]

        for row in masked_rows:
            assert all(val is None for val in row.values())

        for feat, exp_nulls in expected_start_warmup.items():
            actual_start_nulls = sum(r[feat] is None for r in pre_halt_rows)
            assert actual_start_nulls == exp_nulls, (inst, "start", feat, actual_start_nulls, exp_nulls)

        for feat, exp_post_nulls in expected_post_halt_warmup.items():
            actual_post_nulls = sum(r[feat] is None for r in post_halt_rows)
            assert actual_post_nulls == exp_post_nulls, (inst, "post_halt", feat, actual_post_nulls, exp_post_nulls)

