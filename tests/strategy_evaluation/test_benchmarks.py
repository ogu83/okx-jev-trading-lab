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
    evaluate_combined_coin_flip,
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


def test_coin_flip_integer_path_matches_fraction_reference_on_2000_realistic_trades():
    # Addendum item 4: PF, totals, beaten-seed counts and percentiles equal the old Fraction path exactly.
    import random as _random

    from okx_lab.strategy_evaluation.benchmarks import _seed_rng
    from okx_lab.strategy_evaluation.engine import build_executed_trade
    from okx_lab.strategy_evaluation.metrics import compare_profit_factors, compute_profit_factor

    rng = _random.Random(99)
    start = datetime(2024, 3, 1, 0, tzinfo=UTC)
    n = 2000
    prices = [Decimal(f"{20000 + rng.randint(0, 79999)}.{rng.randint(0, 9)}") for _ in range(n + 1)]
    candles = [
        CandleBar("ETH-USDT-SWAP", start + (i - 1) * HOUR, start + i * HOUR, p) for i, p in enumerate(prices)
    ]
    funding = [
        FundingEvent("ETH-USDT-SWAP", start + k * HOUR, Decimal(f"0.0000{rng.randint(1, 999)}"))
        for k in range(8, n, 8)
    ]
    market = build_development_market_data(
        candles, funding, phase_start_utc=start, phase_end_utc=start + n * HOUR
    )
    trades = [
        build_executed_trade(
            inst_id="ETH-USDT-SWAP",
            direction=rng.choice(("long", "short")),
            fold_start_utc=start,
            entry_utc=start + i * HOUR,
            scheduled_exit_utc=start + (i + 1) * HOUR,
            actual_exit_utc=start + (i + 1) * HOUR,
            entry_price=prices[i],
            exit_price=prices[i + 1],
            market=market,
        )
        for i in range(n)
    ]
    model_pf = compute_profit_factor([t.net_bp for t in trades])
    seeds = PREDECLARED_SEEDS[:12]
    fast = evaluate_coin_flip(trades, inst_id="ETH-USDT-SWAP", model_pf=model_pf, seeds=seeds)

    pairs = []
    for t in trades:
        sign = 1 if t.direction == "long" else -1
        edge = sign * (t.gross_price_bp + t.funding_bp)
        pairs.append((edge - Fraction(14), -edge - Fraction(14)))
    ref_pfs, ref_totals, ref_beaten = [], [], 0
    for seed in seeds:
        r = _seed_rng(seed, "ETH-USDT-SWAP")
        wins = Fraction(0)
        losses = Fraction(0)
        for nl, ns in pairs:
            v = nl if r.getrandbits(1) == 0 else ns
            if v > 0:
                wins += v
            elif v < 0:
                losses -= v
        pf = (None, False) if wins == 0 and losses == 0 else (None, True) if losses == 0 else (
            (Fraction(0), False) if wins == 0 else (wins / losses, False))
        ref_pfs.append(pf)
        ref_totals.append(wins - losses)
        ref_beaten += compare_profit_factors(model_pf, pf) > 0
    assert fast.seed_pfs == tuple(ref_pfs)
    assert fast.seed_total_net_bps == tuple(ref_totals)
    assert fast.beaten_seeds == ref_beaten
    assert fast.pf_percentile == Fraction(100 * ref_beaten, len(seeds))


def test_coin_flip_scaled_integer_path_equals_naive_fraction_reference():
    # Performance refactor guard: common-denominator integer sums must equal naive exact Fraction sums.
    import random as _random

    from okx_lab.strategy_evaluation.benchmarks import _seed_rng
    from okx_lab.strategy_evaluation.engine import build_executed_trade
    from okx_lab.strategy_evaluation.metrics import compute_profit_factor

    start = datetime(2024, 3, 1, 0, tzinfo=UTC)
    rng = _random.Random(11)
    prices = [Decimal(f"{60000 + rng.randint(0, 9999)}.{rng.randint(0, 9)}") for _ in range(61)]
    candles = [
        CandleBar("BTC-USDT-SWAP", start + (i - 1) * HOUR, start + i * HOUR, p) for i, p in enumerate(prices)
    ]
    funding = [
        FundingEvent("BTC-USDT-SWAP", start + k * HOUR, Decimal(f"0.0000{rng.randint(1, 99)}"))
        for k in range(1, 60, 7)
    ]
    market = build_development_market_data(
        candles, funding, phase_start_utc=start, phase_end_utc=start + 60 * HOUR
    )
    trades = [
        build_executed_trade(
            inst_id="BTC-USDT-SWAP",
            direction=("long" if i % 2 == 0 else "short"),
            fold_start_utc=start,
            entry_utc=start + i * HOUR,
            scheduled_exit_utc=start + (i + 1) * HOUR,
            actual_exit_utc=start + (i + 1) * HOUR,
            entry_price=prices[i],
            exit_price=prices[i + 1],
            market=market,
        )
        for i in range(0, 59, 1)
    ]
    seeds = PREDECLARED_SEEDS[:20]
    fast = evaluate_coin_flip(trades, inst_id="BTC-USDT-SWAP", model_pf=(None, True), seeds=seeds)

    pairs = []
    for t in sorted(trades, key=lambda x: x.entry_utc):
        sign = 1 if t.direction == "long" else -1
        edge = sign * (t.gross_price_bp + t.funding_bp)
        pairs.append((edge - 14, -edge - 14))
    for seed, pf, total in zip(seeds, fast.seed_pfs, fast.seed_total_net_bps, strict=True):
        r = _seed_rng(seed, "BTC-USDT-SWAP")
        vals = [nl if r.getrandbits(1) == 0 else ns for nl, ns in pairs]
        assert total == sum(vals, Fraction(0))
        assert pf == compute_profit_factor(vals)


def test_combined_coin_flip_pairs_per_swap_seed_streams_and_matches_pooled_draws():
    # Addition 2: Pair (seed, BTC-USDT-SWAP) with (seed, ETH-USDT-SWAP) per seed and
    # verify exact per-seed net_pf, total_net_bp, quantiles and combined model percentile.
    from okx_lab.strategy_evaluation.metrics import compute_profit_factor

    start = datetime(2024, 3, 1, 0, tzinfo=UTC)
    candles = [
        CandleBar("BTC-USDT-SWAP", start - HOUR, start, Decimal(100)),
        CandleBar("BTC-USDT-SWAP", start, start + HOUR, Decimal(103)),      # +300 bp
        CandleBar("BTC-USDT-SWAP", start + HOUR, start + 2 * HOUR, Decimal(101)),
        CandleBar("ETH-USDT-SWAP", start - HOUR, start, Decimal(200)),
        CandleBar("ETH-USDT-SWAP", start, start + HOUR, Decimal(196)),      # -200 bp
        CandleBar("ETH-USDT-SWAP", start + HOUR, start + 2 * HOUR, Decimal(202)),
    ]
    funding = [
        FundingEvent("BTC-USDT-SWAP", start + HOUR, Decimal("0.0005")),     # +5 bp
        FundingEvent("ETH-USDT-SWAP", start + HOUR, Decimal("-0.0003")),    # -3 bp
    ]
    market = build_development_market_data(
        candles, funding, phase_start_utc=start, phase_end_utc=start + 2 * HOUR
    )
    btc_sim = simulate_swap(
        [
            DecisionRow("BTC-USDT-SWAP", start - HOUR, start, start, 0.05, 0.05, 0.90, True),
            DecisionRow("BTC-USDT-SWAP", start, start + HOUR, start, 0.90, 0.05, 0.05, True),
        ],
        market, inst_id="BTC-USDT-SWAP", horizon_hours=1, tau=0.45,
    )
    eth_sim = simulate_swap(
        [
            DecisionRow("ETH-USDT-SWAP", start - HOUR, start, start, 0.90, 0.05, 0.05, True),
            DecisionRow("ETH-USDT-SWAP", start, start + HOUR, start, 0.05, 0.05, 0.90, True),
        ],
        market, inst_id="ETH-USDT-SWAP", horizon_hours=1, tau=0.45,
    )
    seeds = PREDECLARED_SEEDS[:50]
    btc_cf = evaluate_coin_flip(
        btc_sim.trades,
        inst_id="BTC-USDT-SWAP",
        model_pf=compute_profit_factor([t.net_bp for t in btc_sim.trades]),
        seeds=seeds,
    )
    eth_cf = evaluate_coin_flip(
        eth_sim.trades,
        inst_id="ETH-USDT-SWAP",
        model_pf=compute_profit_factor([t.net_bp for t in eth_sim.trades]),
        seeds=seeds,
    )
    combined_model_pf = compute_profit_factor([t.net_bp for t in (*btc_sim.trades, *eth_sim.trades)])
    combined_cf = evaluate_combined_coin_flip(
        {"BTC-USDT-SWAP": btc_cf, "ETH-USDT-SWAP": eth_cf},
        model_combined_pf=combined_model_pf,
    )

    # Recompute directly from pooled per-(seed, inst_id) direction draws for every seed:
    expected_pfs = []
    expected_totals = []
    for s in seeds:
        pooled_bps = []
        for inst, trades in (("BTC-USDT-SWAP", btc_sim.trades), ("ETH-USDT-SWAP", eth_sim.trades)):
            draws = coin_flip_directions(s, inst, len(trades))
            for tr, d in zip(sorted(trades, key=lambda x: x.entry_utc), draws, strict=True):
                orig = 1 if tr.direction == "long" else -1
                flip = 1 if d == "long" else -1
                edge = orig * (tr.gross_price_bp + tr.funding_bp)
                pooled_bps.append(flip * edge - Fraction(14))
        expected_pfs.append(compute_profit_factor(pooled_bps))
        expected_totals.append(sum(pooled_bps, Fraction(0)))

    assert combined_cf.seed_pfs == tuple(expected_pfs)
    assert combined_cf.seed_total_net_bps == tuple(expected_totals)
    d = combined_cf.to_dict()
    assert set(d) >= {"seed_count", "trade_count", "beaten_seeds", "pf_percentile", "finite_pf_quantiles", "total_net_bp_quantiles"}
