"""Synthetic fixture tests for DM6.3 hourly mark-to-market drawdown, PF, and risk-adjusted return."""

from datetime import UTC, datetime
from decimal import Decimal
from fractions import Fraction

import pytest

from okx_lab.signal_dataset.inputs import HOUR
from okx_lab.strategy_evaluation.engine import (
    CandleBar,
    DecisionRow,
    FundingEvent,
    build_development_market_data,
    simulate_swap,
)
from okx_lab.strategy_evaluation.metrics import (
    COST_ASSUMPTIONS,
    beats_buy_and_hold_risk_adjusted,
    compute_maker_sensitivity,
    compute_profit_factor,
    compute_risk_adjusted_return,
    hourly_mtm_equity_curve,
    max_drawdown_from_curve,
    summarize_swap_simulation,
)

INST = "BTC-USDT-SWAP"


def test_hand_computed_hourly_mtm_drawdown_with_flat_and_masked_hours():
    # Point 5: Hand-computed 6-hour phase [00:00, 06:00]:
    # Trade: 4h long entered at 01:00 (P_entry = close[00:00] = 100), exits at 05:00 (P_exit = close[04:00] = 103).
    # Grid marks (starting from pre-phase anchor 0 bp):
    # - Anchor: 0 bp (peak = 0)
    # - T=00:00 (flat): 0 bp
    # - T=01:00 (entry at P=100, -7 bp entry cost paid): -7 bp
    # - T=02:00 (bar 01:00 close=102 => +200 bp, -7 bp entry, -3 bp funding at 02:00): +190 bp (new peak = 190)
    # - T=03:00 (bar 02:00 is MASKED => carries last mark +190 bp)
    # - T=04:00 (bar 03:00 close=99 => -100 bp, -7 bp entry, -3 bp settled funding): -110 bp (drawdown = 190 - (-110) = 300 bp!)
    # - T=05:00 (exit at bar 04:00 close=103 => +300 bp - 14 bp RT - 3 bp funding): +283 bp (closed trade net_bp = +283)
    # - T=06:00 (flat): +283 bp
    start = datetime(2024, 3, 1, 0, tzinfo=UTC)
    # Bars opening at -01:00, 00:00, 01:00, 02:00(masked), 03:00, 04:00, 05:00
    closes = [100, 100, 102, 50, 99, 103, 103]
    candles = [
        CandleBar(INST, start + (i - 1) * HOUR, start + i * HOUR, Decimal(p), is_masked=(i == 3))
        for i, p in enumerate(closes)
    ]
    funding = [FundingEvent(INST, start + 2 * HOUR, Decimal("0.0003"))]  # +3 bp paid by long at 02:00
    market = build_development_market_data(
        candles, funding, phase_start_utc=start, phase_end_utc=start + 6 * HOUR
    )
    decisions = [
        DecisionRow(INST, start, start + HOUR, start, 0.05, 0.05, 0.90, True),
    ]
    sim = simulate_swap(decisions, market, inst_id=INST, horizon_hours=4, tau=0.45)
    assert len(sim.trades) == 1
    assert sim.trades[0].net_bp == Fraction(283)

    curve = hourly_mtm_equity_curve(sim.trades, market, inst_id=INST)
    assert curve == (
        Fraction(0),     # anchor
        Fraction(0),     # 00:00 flat
        Fraction(-7),    # 01:00 entry (-7 bp)
        Fraction(190),   # 02:00 +200 - 7 - 3
        Fraction(190),   # 03:00 masked -> carries +190
        Fraction(-110),  # 04:00 -100 - 7 - 3
        Fraction(283),   # 05:00 closed +300 - 14 - 3
        Fraction(283),   # 06:00 flat
    )
    assert max_drawdown_from_curve(curve) == Fraction(300)

    summary = summarize_swap_simulation(sim, market, fold_starts=[start])
    assert summary.max_drawdown_bp == Fraction(300)
    assert summary.closed_trade_max_drawdown_bp == Fraction(0)
    assert summary.risk_adjusted_return == Fraction(283, 300)
    assert summary.cost_assumptions == COST_ASSUMPTIONS

    maker = compute_maker_sensitivity(sim.trades, maker_fee_bp_per_fill=2, adverse_slippage_bp_per_fill=2)
    assert maker["sensitivity_only"] is True
    assert maker["total_net_bp"] == float(Fraction(283 + 6))  # 8 bp RT instead of 14 bp RT


def test_exact_fast_drawdown_matches_naive_reference_and_sum_variant():
    # Performance refactor guard: the prefiltered/integer drawdown paths must equal a naive exact reference.
    import random
    from okx_lab.strategy_evaluation.metrics import max_drawdown_of_sum

    def naive(curve):
        peak = curve[0]
        best = Fraction(0)
        for v in curve:
            if v > peak:
                peak = v
            best = max(best, peak - v)
        return best

    rng = random.Random(7)
    for _ in range(25):
        n = rng.randint(1, 60)
        a = [Fraction(rng.randint(-5000, 5000), rng.randint(1, 60000)) for _ in range(n)]
        b = [Fraction(rng.randint(-5000, 5000), rng.randint(1, 60000)) for _ in range(n)]
        # repeat objects (flat hours share identity) and near-ties within the float margin
        a = [a[i // 3] for i in range(n)]
        a[-1] = a[0] + Fraction(1, 10**12)
        assert max_drawdown_from_curve(a) == naive(a)
        total = [x + y for x, y in zip(a, b, strict=True)]
        assert max_drawdown_of_sum([a, b]) == naive(total)
    # Regression guard: long flat stretches at the peak must stay linear-time (identity-deduplicated).
    flat = [Fraction(5, 7)] + [Fraction(1, 3)] * 20000 + [Fraction(1, 5)]
    import time as _time
    started = _time.perf_counter()
    assert max_drawdown_from_curve(flat) == Fraction(5, 7) - Fraction(1, 5)
    assert max_drawdown_of_sum([flat, flat]) == 2 * (Fraction(5, 7) - Fraction(1, 5))
    assert _time.perf_counter() - started < 5.0
    top_flat = [Fraction(1, 3)] * 20000 + [Fraction(1, 7)]
    assert max_drawdown_from_curve(top_flat) == Fraction(1, 3) - Fraction(1, 7)
    assert max_drawdown_from_curve([Fraction(1, 3)] * 20000) == Fraction(0)
    assert max_drawdown_from_curve([]) == Fraction(0)
    assert max_drawdown_of_sum([[], []]) == Fraction(0)


def test_integer_sum_paths_equal_fraction_reference_on_2000_realistic_trades():
    # Addendum item 4: the scaled-integer path must return exactly the reference Fraction results.
    import random
    from decimal import Decimal

    from okx_lab.strategy_evaluation.metrics import exact_sum, scaled_integer_view

    def reference_pf(values):
        wins = sum((v for v in values if v > 0), Fraction(0))
        losses = sum((-v for v in values if v < 0), Fraction(0))
        if wins == 0 and losses == 0:
            return None, False
        if losses == 0:
            return None, True
        if wins == 0:
            return Fraction(0), False
        return wins / losses, False

    rng = random.Random(2026)
    values = []
    for _ in range(2000):
        entry = Fraction(Decimal(f"{rng.randint(20000, 99999)}.{rng.randint(0, 9)}"))
        exit_ = Fraction(Decimal(f"{rng.randint(20000, 99999)}.{rng.randint(0, 9)}"))
        sign = rng.choice((-1, 1))
        funding = Fraction(Decimal(f"0.0000{rng.randint(1, 999)}"))
        values.append(Fraction(10000) * sign * (exit_ - entry) / entry - 14 - Fraction(10000) * sign * funding)
    for subset in (values, values[:1], values[:50], [Fraction(0), Fraction(0)], [], [abs(v) for v in values[:30]],
                   [-abs(v) for v in values[:30]]):
        assert compute_profit_factor(subset) == reference_pf(subset)
        assert exact_sum(subset) == sum(subset, Fraction(0))
    scale, ints = scaled_integer_view(values[:20])
    assert [Fraction(i, scale) for i in ints] == values[:20]


def test_profit_factor_and_risk_adjusted_return_edge_cases():
    # Point 6: PF edge cases (zero losses, zero wins, zero trades, zero-net trades)
    assert compute_profit_factor([]) == (None, False)
    assert compute_profit_factor([Fraction(0), Fraction(0)]) == (None, False)
    assert compute_profit_factor([Fraction(25), Fraction(15)]) == (None, True)
    assert compute_profit_factor([Fraction(-10), Fraction(-5)]) == (Fraction(0), False)
    assert compute_profit_factor([Fraction(30), Fraction(0), Fraction(-20)]) == (Fraction(3, 2), False)

    # Risk-adjusted return edge cases:
    # 1) total_net_bp <= 0 always fails regardless of drawdown (even if benchmark is worse)
    assert compute_risk_adjusted_return(Fraction(0), Fraction(0)) == (Fraction(0), False)
    assert compute_risk_adjusted_return(Fraction(-5), Fraction(10)) == (Fraction(-1, 2), False)
    assert beats_buy_and_hold_risk_adjusted(
        model_total_bp=Fraction(0), model_dd_bp=Fraction(0),
        benchmark_total_bp=Fraction(-500), benchmark_dd_bp=Fraction(600),
    ) is False
    assert beats_buy_and_hold_risk_adjusted(
        model_total_bp=Fraction(-1), model_dd_bp=Fraction(2),
        benchmark_total_bp=Fraction(-500), benchmark_dd_bp=Fraction(10),
    ) is False

    # 2) max_drawdown_bp == 0 with total_net_bp > 0 is infinite and dominates finite benchmark
    assert compute_risk_adjusted_return(Fraction(50), Fraction(0)) == (None, True)
    assert beats_buy_and_hold_risk_adjusted(
        model_total_bp=Fraction(10), model_dd_bp=Fraction(0),
        benchmark_total_bp=Fraction(1000), benchmark_dd_bp=Fraction(1),
    ) is True
    assert beats_buy_and_hold_risk_adjusted(
        model_total_bp=Fraction(1000), model_dd_bp=Fraction(1),
        benchmark_total_bp=Fraction(10), benchmark_dd_bp=Fraction(0),
    ) is False

    # 3) Both infinite compare by total_net_bp
    assert beats_buy_and_hold_risk_adjusted(
        model_total_bp=Fraction(20), model_dd_bp=Fraction(0),
        benchmark_total_bp=Fraction(15), benchmark_dd_bp=Fraction(0),
    ) is True
    assert beats_buy_and_hold_risk_adjusted(
        model_total_bp=Fraction(15), model_dd_bp=Fraction(0),
        benchmark_total_bp=Fraction(15), benchmark_dd_bp=Fraction(0),
    ) is False

    # 4) Exact rational comparison on positive finite ratios
    assert beats_buy_and_hold_risk_adjusted(
        model_total_bp=Fraction(101), model_dd_bp=Fraction(100),
        benchmark_total_bp=Fraction(100), benchmark_dd_bp=Fraction(100),
    ) is True
    assert beats_buy_and_hold_risk_adjusted(
        model_total_bp=Fraction(50), model_dd_bp=Fraction(100),
        benchmark_total_bp=Fraction(-20), benchmark_dd_bp=Fraction(100),
    ) is True
