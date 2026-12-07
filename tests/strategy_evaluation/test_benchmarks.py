"""Synthetic fixture tests for DM6.4 funded buy-and-hold and 1,000-seed coin-flip benchmarks."""

from datetime import UTC, datetime
from decimal import Decimal
from fractions import Fraction

from okx_lab.signal_dataset.inputs import HOUR, INSTRUMENTS
from okx_lab.strategy_evaluation.benchmarks import (
    PREDECLARED_SEEDS,
    SEED_BASE,
    SEED_COUNT,
    coin_flip_directions,
    evaluate_buy_and_hold,
    evaluate_buy_and_hold_suite,
    evaluate_coin_flip,
    exceeds_coin_flip_p95,
)
from okx_lab.strategy_evaluation.engine import (
    CandleBar,
    DecisionRow,
    FundingEvent,
    build_development_market_data,
    simulate_swap,
)
from okx_lab.strategy_evaluation.metrics import hourly_mtm_equity_curve, max_drawdown_from_curve


def test_buy_and_hold_uses_identical_hourly_mtm_drawdown_and_funding_rules():
    # 4-hour synthetic phase [00:00, 04:00]:
    # BTC: P(00:00)=100 -> P(01:00)=105 (+500-7=+493) -> P(02:00) masked (carries +493)
    #      -> P(03:00)=98 (-200 - 7 - 5 funding at 03:00 = -212; dd = 493 - (-212) = 705 bp)
    #      -> P(04:00)=104 (+400 - 14 RT - 5 funding = +381 bp).
    start = datetime(2024, 3, 1, 0, tzinfo=UTC)
    btc_closes = [100, 105, 70, 98, 104]
    eth_closes = [200, 202, 204, 206, 210]  # 0 -> -7 -> +93 -> +193 -> +293 -> +488 (dd = 7 bp!)
    candles = []
    for i, (bp, ep) in enumerate(zip(btc_closes, eth_closes, strict=True)):
        candles.append(
            CandleBar("BTC-USDT-SWAP", start + (i - 1) * HOUR, start + i * HOUR, Decimal(bp), is_masked=(i == 2))
        )
        candles.append(
            CandleBar("ETH-USDT-SWAP", start + (i - 1) * HOUR, start + i * HOUR, Decimal(ep), is_masked=False)
        )
    funding = [
        FundingEvent("BTC-USDT-SWAP", start, Decimal("0.0010")),             # == phase_start -> EXCLUDED
        FundingEvent("BTC-USDT-SWAP", start + 3 * HOUR, Decimal("0.0005")),  # +5 bp paid by long -> -5 bp
        FundingEvent("ETH-USDT-SWAP", start + 4 * HOUR, Decimal("-0.0002")), # == phase_end, -2 bp -> +2 bp received by long
    ]
    market = build_development_market_data(
        candles, funding, phase_start_utc=start, phase_end_utc=start + 4 * HOUR
    )

    btc_bh = evaluate_buy_and_hold(market, inst_id="BTC-USDT-SWAP")
    assert btc_bh.gross_price_bp == Fraction(400)
    assert btc_bh.funding_bp == Fraction(-5)
    assert btc_bh.total_net_bp == Fraction(381)
    expected_curve = hourly_mtm_equity_curve([btc_bh.trade], market, inst_id="BTC-USDT-SWAP")
    assert expected_curve == (
        Fraction(0),
        Fraction(-7),
        Fraction(493),
        Fraction(493),
        Fraction(-212),
        Fraction(381),
    )
    assert btc_bh.max_drawdown_bp == max_drawdown_from_curve(expected_curve) == Fraction(705)
    assert btc_bh.risk_adjusted_return == Fraction(381, 705)

    eth_bh = evaluate_buy_and_hold(market, inst_id="ETH-USDT-SWAP")
    assert eth_bh.gross_price_bp == Fraction(500)
    assert eth_bh.funding_bp == Fraction(2)
    assert eth_bh.total_net_bp == Fraction(488)
    assert eth_bh.max_drawdown_bp == Fraction(7)
    assert eth_bh.risk_adjusted_return == Fraction(488, 7)

    suite = evaluate_buy_and_hold_suite(market)
    assert set(suite["swaps"]) == set(INSTRUMENTS)
    assert suite["combined"]["total_net_bp"] == float(Fraction(381 + 488))


def test_coin_flip_flips_price_and_funding_signs_is_deterministic_and_enforces_strict_951():
    # Point 7: Same intervals, both price and funding signs flip, per-(seed, inst_id) streams,
    # identical output on rerun, strict >= 951 / 1,000 exceedance.
    assert SEED_BASE == 202612070000
    assert SEED_COUNT == 1000
    assert len(PREDECLARED_SEEDS) == 1000
    assert PREDECLARED_SEEDS[0] == 202612070000 and PREDECLARED_SEEDS[-1] == 202612070999

    # Stream independence per (seed, inst_id)
    btc_draws = coin_flip_directions(SEED_BASE, "BTC-USDT-SWAP", 32)
    eth_draws = coin_flip_directions(SEED_BASE, "ETH-USDT-SWAP", 32)
    assert btc_draws != eth_draws
    assert coin_flip_directions(SEED_BASE, "BTC-USDT-SWAP", 32) == btc_draws

    # Single trade: P_entry=100 -> P_exit=101 (+100 bp price), funding=+0.0010 (+10 bp rate).
    # Long: +100 - 10 - 14 = +76 bp. Short: -100 + 10 - 14 = -104 bp.
    start = datetime(2024, 3, 1, 0, tzinfo=UTC)
    candles = [
        CandleBar("BTC-USDT-SWAP", start - HOUR, start, Decimal(100)),
        CandleBar("BTC-USDT-SWAP", start, start + HOUR, Decimal(101)),
    ]
    funding = [FundingEvent("BTC-USDT-SWAP", start + HOUR, Decimal("0.0010"))]
    market = build_development_market_data(
        candles, funding, phase_start_utc=start, phase_end_utc=start + HOUR
    )
    sim = simulate_swap(
        [DecisionRow("BTC-USDT-SWAP", start - HOUR, start, start, 0.05, 0.05, 0.90, True)],
        market, inst_id="BTC-USDT-SWAP", horizon_hours=1, tau=0.45,
    )
    assert len(sim.trades) == 1 and sim.trades[0].net_bp == Fraction(76)

    long_seed = next(s for s in PREDECLARED_SEEDS if coin_flip_directions(s, "BTC-USDT-SWAP", 1) == ("long",))
    short_seed = next(s for s in PREDECLARED_SEEDS if coin_flip_directions(s, "BTC-USDT-SWAP", 1) == ("short",))

    long_cf = evaluate_coin_flip(sim.trades, inst_id="BTC-USDT-SWAP", model_pf=(None, True), seeds=(long_seed,))
    short_cf = evaluate_coin_flip(sim.trades, inst_id="BTC-USDT-SWAP", model_pf=(None, True), seeds=(short_seed,))
    assert long_cf.seed_total_net_bps == (Fraction(76),)
    assert short_cf.seed_total_net_bps == (Fraction(-104),)

    full_1 = evaluate_coin_flip(sim.trades, inst_id="BTC-USDT-SWAP", model_pf=(None, True))
    full_2 = evaluate_coin_flip(sim.trades, inst_id="BTC-USDT-SWAP", model_pf=(None, True))
    assert full_1.to_dict() == full_2.to_dict()

    # Exact strict boundary check on 1,000 seeds: 950/1,000 fails, 951/1,000 passes.
    assert exceeds_coin_flip_p95(beaten_seeds=950, seed_count=1000) is False
    assert exceeds_coin_flip_p95(beaten_seeds=951, seed_count=1000) is True
