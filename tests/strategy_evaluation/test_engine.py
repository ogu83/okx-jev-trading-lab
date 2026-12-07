"""Synthetic fixture tests for the DM6.3 non-overlapping development PnL engine."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from fractions import Fraction

import pytest

from okx_lab.signal_dataset.inputs import HOUR, Hour
from okx_lab.signal_dataset.labels import build_labels
from okx_lab.strategy_evaluation.engine import (
    DEV_PHASE_END,
    DEV_PHASE_START,
    CandleBar,
    DecisionRow,
    FundingEvent,
    build_development_market_data,
    simulate_swap,
)

INST = "BTC-USDT-SWAP"


def make_candles(start: datetime, closes: list[str | int], *, masked_indices: set[int] = frozenset()) -> list[CandleBar]:
    bars = []
    for idx, price in enumerate(closes):
        open_time = start + idx * HOUR
        bars.append(
            CandleBar(
                inst_id=INST,
                open_time=open_time,
                close_time=open_time + HOUR,
                close=Decimal(str(price)),
                is_masked=(idx in masked_indices),
            )
        )
    return bars


def make_decision(
    decision_utc: datetime,
    probs: tuple[float, float, float],
    *,
    available: bool = True,
    fold_start_utc: datetime | None = None,
    phase: str = "development",
) -> DecisionRow:
    fold = fold_start_utc or datetime(decision_utc.year, decision_utc.month, 1, tzinfo=UTC)
    return DecisionRow(
        inst_id=INST,
        bar_open_utc=decision_utc - HOUR,
        decision_utc=decision_utc,
        fold_start_utc=fold,
        p_short=probs[0],
        p_no_trade=probs[1],
        p_long=probs[2],
        available=available,
        phase=phase,
    )


def test_decisions_are_recomputed_per_tau_via_direction_model_rule():
    # Point 1: A row with max p = 0.42 abstains at provisional 0.45 and at 0.50,
    # but trades at 0.40; a row with max p = 0.47 trades at 0.45 but abstains at 0.50.
    start = datetime(2024, 3, 1, 0, tzinfo=UTC)
    candles = make_candles(start - HOUR, [100, 101, 102, 103])
    market = build_development_market_data(
        candles, [], phase_start_utc=start, phase_end_utc=start + 3 * HOUR
    )
    decisions = [
        make_decision(start, (0.20, 0.38, 0.42)),
        make_decision(start + HOUR, (0.47, 0.30, 0.23)),
        make_decision(start + 2 * HOUR, (0.10, 0.10, 0.80), available=False),
    ]

    at_40 = simulate_swap(decisions, market, inst_id=INST, horizon_hours=1, tau=0.40)
    at_45 = simulate_swap(decisions, market, inst_id=INST, horizon_hours=1, tau=0.45)
    at_50 = simulate_swap(decisions, market, inst_id=INST, horizon_hours=1, tau=0.50)

    assert [(t.entry_utc, t.direction) for t in at_40.trades] == [
        (start, "long"),
        (start + HOUR, "short"),
    ]
    assert [(t.entry_utc, t.direction) for t in at_45.trades] == [
        (start + HOUR, "short"),
    ]
    assert at_50.trades == ()


@pytest.mark.parametrize("horizon", [1, 4, 8])
def test_gross_price_bp_matches_signal_dataset_forward_return_invariant(horizon):
    # Point 2: Prices come strictly from Stage 0 candles (DecisionRow has no forward_return/label).
    # Without halts or funding, gross_price_bp == 10_000 * s * forward_return exactly.
    origin = datetime(2024, 3, 1, 0, tzinfo=UTC)
    prices = [Decimal(1000 + (i * 7) - (i % 3) * 11) for i in range(20)]
    hours = [
        Hour(INST, origin + i * HOUR, masked=False, ohlc=(p, p, p, p))
        for i, p in enumerate(prices)
    ]
    targets = build_labels(hours, horizon, hours[-1].decision_utc)
    candles = [
        CandleBar(INST, h.bar_open_utc, h.decision_utc, h.ohlc[3], is_masked=False)
        for h in hours
    ]
    phase_start = hours[0].decision_utc
    phase_end = hours[-1].decision_utc
    market = build_development_market_data(
        candles, [], phase_start_utc=phase_start, phase_end_utc=phase_end
    )

    for idx, direction in ((0, "long"), (2, "short")):
        decision_utc = hours[idx].decision_utc
        probs = (0.10, 0.10, 0.80) if direction == "long" else (0.80, 0.10, 0.10)
        sim = simulate_swap(
            [make_decision(decision_utc, probs)],
            market,
            inst_id=INST,
            horizon_hours=horizon,
            tau=0.45,
        )
        assert len(sim.trades) == 1
        trade = sim.trades[0]
        sign = 1 if direction == "long" else -1
        entry_close = hours[idx].ohlc[3]
        exit_close = hours[idx + horizon].ohlc[3]
        exact_from_candles = Fraction(10_000) * sign * (Fraction(exit_close) - Fraction(entry_close)) / Fraction(entry_close)
        assert trade.gross_price_bp == exact_from_candles
        assert trade.net_bp == exact_from_candles - Fraction(14)
        # build_labels stores Decimal division (28 significant digits); verify full-precision agreement
        # and exact rational equality when entry_close divides a power of 10 (idx == 0, entry_close == 1000).
        forward_return = targets[hours[idx].bar_open_utc].forward_return
        assert Decimal(trade.gross_price_bp.numerator) / Decimal(trade.gross_price_bp.denominator) == (
            Decimal(10_000) * sign * forward_return
        )
        if idx == 0:
            assert trade.gross_price_bp == Fraction(10_000) * sign * Fraction(forward_return)


def test_non_overlap_ignores_in_position_signals_and_allows_back_to_back_handoff():
    start = datetime(2024, 3, 1, 0, tzinfo=UTC)
    candles = make_candles(start - HOUR, [100, 101, 102, 103, 104, 105, 106, 107, 108, 109])
    phase_end = start + 9 * HOUR
    market = build_development_market_data(
        candles, [], phase_start_utc=start, phase_end_utc=phase_end
    )
    decisions = [
        make_decision(start, (0.1, 0.1, 0.8)),             # enters [00:00, 04:00)
        make_decision(start + HOUR, (0.9, 0.05, 0.05)),    # ignored (no reversal)
        make_decision(start + 2 * HOUR, (0.05, 0.05, 0.9)),# ignored (no stacking)
        make_decision(start + 4 * HOUR, (0.8, 0.1, 0.1)),  # back-to-back enters [04:00, 08:00)
        make_decision(start + 8 * HOUR, (0.1, 0.1, 0.8)),  # 08:00 + 4h > 09:00 -> horizon_exceeds_phase_end
    ]
    sim = simulate_swap(decisions, market, inst_id=INST, horizon_hours=4, tau=0.45)
    assert [(t.entry_utc, t.actual_exit_utc, t.direction) for t in sim.trades] == [
        (start, start + 4 * HOUR, "long"),
        (start + 4 * HOUR, start + 8 * HOUR, "short"),
    ]
    assert sim.ignored_in_position == 2
    assert sim.horizon_exceeds_phase_end == 1


def test_structural_holdout_wall_slices_out_holdout_data_and_blocks_lookups():
    # Point 3: Candles and funding past DEV_PHASE_END (2025-09-01 00:00Z) are sliced out
    # before reaching PhaseMarketData, and any lookup or decision at/past the wall raises.
    wall = DEV_PHASE_END
    phase_start = wall - 4 * HOUR
    candles = make_candles(
        phase_start - HOUR,
        [100, 101, 102, 103, 104, 999, 1000],  # last 2 open at 2025-09-01 00:00Z and 01:00Z (holdout!)
    )
    funding = [
        FundingEvent(INST, wall - 8 * HOUR, Decimal("0.0001")),
        FundingEvent(INST, wall - HOUR, Decimal("0.0002")),
        FundingEvent(INST, wall + 8 * HOUR, Decimal("0.0500")),  # holdout settlement: must be stripped!
    ]
    market = build_development_market_data(
        candles, funding, phase_start_utc=phase_start, phase_end_utc=wall
    )
    # Holdout candles (open_time >= 2025-09-01 00:00Z) are physically absent from market
    assert all(bar.open_time < wall and bar.close_time <= wall for bar in market.candles_for(INST))
    assert all(ev.settlement_time <= wall for ev in market.funding_for(INST))
    with pytest.raises(ValueError, match="Holdout|phase wall"):
        market.reference_price(INST, wall + HOUR)
    with pytest.raises(ValueError, match="Holdout|phase wall"):
        market.funding_in_interval(INST, wall - HOUR, wall + HOUR)

    # Engine refuses holdout phase rows and rows with decision_utc >= DEV_PHASE_END
    valid_row = make_decision(phase_start, (0.1, 0.1, 0.8))
    with pytest.raises(ValueError, match="development"):
        simulate_swap([make_decision(phase_start, (0.1, 0.1, 0.8), phase="holdout")], market,
                      inst_id=INST, horizon_hours=1, tau=0.45)
    with pytest.raises(ValueError, match="2025-09-01|phase"):
        simulate_swap([valid_row, make_decision(wall, (0.1, 0.1, 0.8))], market,
                      inst_id=INST, horizon_hours=1, tau=0.45)


def test_funding_boundaries_signs_and_8h_two_settlement_span():
    # Point 4a: Exact (entry, exit] boundaries, long/short signs, and an 8h trade spanning 2 settlements.
    start = datetime(2024, 3, 1, 8, tzinfo=UTC)
    candles = make_candles(start - HOUR, [1000] * 18)  # zero price move -> gross_price_bp == 0
    funding = [
        FundingEvent(INST, start, Decimal("0.0010")),                            # == entry (08:00:00Z) -> EXCLUDED
        FundingEvent(INST, start + timedelta(seconds=2), Decimal("0.0003")),     # 08:00:02Z (+3 bp) -> INCLUDED
        FundingEvent(INST, start + 8 * HOUR, Decimal("0.0005")),                 # 16:00:00Z == exit (+5 bp) -> INCLUDED
        FundingEvent(INST, start + 16 * HOUR, Decimal("-0.0004")),               # 00:00:00Z next day (-4 bp) -> INCLUDED in trade 2
    ]
    market = build_development_market_data(
        candles, funding, phase_start_utc=start, phase_end_utc=start + 16 * HOUR
    )
    decisions = [
        make_decision(start, (0.1, 0.1, 0.8)),            # 8h long [08:00, 16:00]: spans 08:00:02Z (+3bp) & 16:00:00Z (+5bp)
        make_decision(start + 8 * HOUR, (0.8, 0.1, 0.1)), # 8h short [16:00, 00:00]: 16:00:00Z excluded; 00:00:00Z (-4bp) included
    ]
    sim = simulate_swap(decisions, market, inst_id=INST, horizon_hours=8, tau=0.45)
    assert len(sim.trades) == 2
    long_trade, short_trade = sim.trades

    # Hand-computed long: gross 0 bp, funding -(3 + 5) = -8 bp, cost -14 bp => net = -22 bp
    assert long_trade.settlement_count == 2
    assert long_trade.funding_bp == Fraction(-8)
    assert long_trade.net_bp == Fraction(-22)

    # Hand-computed short on negative rate -4 bp: funding -(-1)*(-4) = -4 bp, cost -14 bp => net = -18 bp
    assert short_trade.settlement_count == 1
    assert short_trade.funding_bp == Fraction(-4)
    assert short_trade.net_bp == Fraction(-18)


def test_december_18_halt_point_in_time_entry_and_20z_extended_exit_with_delayed_funding():
    # Point 4b & Decision 5: 1h long entered 2022-12-18 08:00Z (bar 07:00 unmasked, close=16700)
    # cannot exit during masked bars 08:00..18:00Z, exits at 20:00Z with P_exit = close[19:00] = 16867
    # (+100 bp), and includes the delayed 2022-12-18 18:54:00Z settlement (-0.125 bp => +0.125 bp to long).
    day = datetime(2022, 12, 18, 0, tzinfo=UTC)
    closes = [16700] * 24
    closes[19] = 16867  # bar opening 19:00Z, closing 20:00Z (+1.00% = +100 bp)
    closes[20] = 16867
    masked = set(range(8, 19))  # bars 08:00Z..18:00Z masked (11 masked hours)
    candles = make_candles(day, closes, masked_indices=masked)
    funding = [
        FundingEvent(INST, day + 8 * HOUR, Decimal("0.000100")),  # 08:00:00Z == entry -> excluded
        FundingEvent(INST, datetime(2022, 12, 18, 18, 54, tzinfo=UTC), Decimal("-0.0000125")),  # delayed 16:00Z!
    ]
    market = build_development_market_data(
        candles, funding, phase_start_utc=day + HOUR, phase_end_utc=day + 22 * HOUR
    )
    decisions = [
        make_decision(day + 8 * HOUR, (0.05, 0.05, 0.90), available=True),   # 08:00Z: bar 07:00 unmasked -> ENTERS!
        make_decision(day + 9 * HOUR, (0.90, 0.05, 0.05), available=False),  # 09:00Z: masked & in position
        make_decision(day + 20 * HOUR, (0.90, 0.05, 0.05), available=True),  # 20:00Z: back-to-back short after exit
    ]
    # Also verify a standalone masked entry when flat is counted as halt_blocked_entries
    flat_masked = simulate_swap(
        [make_decision(day + 9 * HOUR, (0.05, 0.05, 0.90), available=True)],
        market, inst_id=INST, horizon_hours=1, tau=0.45,
    )
    assert flat_masked.trades == () and flat_masked.halt_blocked_entries == 1

    sim = simulate_swap(decisions, market, inst_id=INST, horizon_hours=1, tau=0.45)
    assert len(sim.trades) == 2
    halted_trade = sim.trades[0]
    assert halted_trade.entry_utc == datetime(2022, 12, 18, 8, tzinfo=UTC)
    assert halted_trade.scheduled_exit_utc == datetime(2022, 12, 18, 9, tzinfo=UTC)
    assert halted_trade.actual_exit_utc == datetime(2022, 12, 18, 20, tzinfo=UTC)
    assert halted_trade.halt_extended is True
    assert halted_trade.extension_hours == 11
    assert halted_trade.entry_price == Decimal("16700")
    assert halted_trade.exit_price == Decimal("16867")
    assert halted_trade.gross_price_bp == Fraction(100)
    assert halted_trade.funding_bp == Fraction(1, 8)  # +0.125 bp
    assert halted_trade.net_bp == Fraction(689, 8)    # 100 - 14 + 0.125 = 86.125 bp
    assert sim.halt_extended_exits == 1


def test_exact_decimal_enforcement_rejects_float_prices_and_rates():
    # Point 9: Prices and funding rates must be Decimal, never float.
    stamp = datetime(2024, 3, 1, 0, tzinfo=UTC)
    with pytest.raises(TypeError, match="Decimal"):
        CandleBar(INST, stamp, stamp + HOUR, 100.5, is_masked=False)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="Decimal"):
        FundingEvent(INST, stamp, 0.0001)  # type: ignore[arg-type]


def test_wall_boundary_includes_exact_phase_end_settlement_and_excludes_later():
    # Addition 1: Settlement at 2025-09-01 00:00:00Z is inside PhaseMarketData and included
    # in both a trade exiting at the wall and buy-and-hold; 2025-09-01 08:00:00Z is absent.
    from okx_lab.strategy_evaluation.benchmarks import evaluate_buy_and_hold

    wall = DEV_PHASE_END  # 2025-09-01 00:00:00+00:00
    phase_start = wall - 4 * HOUR  # 2025-08-31 20:00:00+00:00
    candles = make_candles(phase_start - HOUR, [1000, 1000, 1000, 1000, 1000, 9999])
    at_wall = FundingEvent(INST, wall, Decimal("0.0004"))               # +4 bp at 2025-09-01 00:00:00Z
    after_wall = FundingEvent(INST, wall + 8 * HOUR, Decimal("0.0500")) # +500 bp at 2025-09-01 08:00:00Z
    market = build_development_market_data(
        candles, [at_wall, after_wall], phase_start_utc=phase_start, phase_end_utc=wall
    )

    assert market.funding_for(INST) == (at_wall,)
    sim = simulate_swap(
        [make_decision(phase_start, (0.05, 0.05, 0.90))],
        market, inst_id=INST, horizon_hours=4, tau=0.45,
    )
    assert len(sim.trades) == 1
    assert sim.trades[0].actual_exit_utc == wall
    assert sim.trades[0].settlement_count == 1
    assert sim.trades[0].funding_bp == Fraction(-4)

    bh = evaluate_buy_and_hold(market, inst_id=INST)
    assert bh.trade.actual_exit_utc == wall
    assert bh.trade.settlement_count == 1
    assert bh.funding_bp == Fraction(-4)
