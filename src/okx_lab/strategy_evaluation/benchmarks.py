"""Funded long perpetual buy-and-hold and predeclared 1,000-seed coin-flip benchmarks."""

from __future__ import annotations

import hashlib
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from fractions import Fraction

from okx_lab.signal_dataset.inputs import INSTRUMENTS

from .engine import (
    ROUND_TRIP_COST_BP,
    ExecutedTrade,
    PhaseMarketData,
    build_executed_trade,
)
from .metrics import (
    COST_ASSUMPTIONS,
    compare_profit_factors,
    compute_risk_adjusted_return,
    hourly_mtm_equity_curve,
    max_drawdown_from_curve,
)

SEED_BASE = 202612070000
SEED_COUNT = 1000
PREDECLARED_SEEDS: tuple[int, ...] = tuple(SEED_BASE + i for i in range(SEED_COUNT))
COIN_FLIP_QUANTILE_THRESHOLD = Fraction(95, 100)


def exceeds_coin_flip_p95(*, beaten_seeds: int, seed_count: int) -> bool:
    """Strict exceedance (> 95th percentile): requires >= 951 / 1,000 beaten seeds."""
    if seed_count <= 0 or beaten_seeds < 0:
        return False
    return Fraction(beaten_seeds, seed_count) > COIN_FLIP_QUANTILE_THRESHOLD


def _seed_rng(seed: int, inst_id: str) -> random.Random:
    digest = hashlib.sha256(f"{seed}:{inst_id}".encode("ascii")).digest()
    return random.Random(int.from_bytes(digest, "big"))


def coin_flip_directions(seed: int, inst_id: str, count: int) -> tuple[str, ...]:
    """Deterministic fair 50/50 stream derived strictly from (seed, inst_id)."""
    if inst_id not in INSTRUMENTS:
        raise ValueError(f"Unsupported instrument: {inst_id!r}")
    if count < 0:
        raise ValueError("count must be non-negative")
    rng = _seed_rng(seed, inst_id)
    return tuple("long" if rng.getrandbits(1) == 0 else "short" for _ in range(count))


@dataclass(frozen=True)
class SwapBenchmarkMetrics:
    inst_id: str
    trade: ExecutedTrade
    gross_price_bp: Fraction
    fee_slippage_bp: Fraction
    funding_bp: Fraction
    total_net_bp: Fraction
    max_drawdown_bp: Fraction
    risk_adjusted_return: Fraction | None
    infinite_risk_adjusted_return: bool
    mtm_curve: tuple[Fraction, ...]
    cost_assumptions: Mapping[str, object] = field(default_factory=lambda: COST_ASSUMPTIONS)

    def to_dict(self) -> dict:
        return {
            "cost_assumptions": dict(self.cost_assumptions),
            "entry_utc": self.trade.entry_utc.isoformat(),
            "exit_utc": self.trade.actual_exit_utc.isoformat(),
            "settlement_count": self.trade.settlement_count,
            "gross_price_bp": float(self.gross_price_bp),
            "fee_slippage_bp": float(self.fee_slippage_bp),
            "funding_bp": float(self.funding_bp),
            "total_net_bp": float(self.total_net_bp),
            "max_drawdown_bp": float(self.max_drawdown_bp),
            "risk_adjusted_return": (
                float(self.risk_adjusted_return) if self.risk_adjusted_return is not None else None
            ),
            "infinite_risk_adjusted_return": self.infinite_risk_adjusted_return,
        }


def evaluate_buy_and_hold(market: PhaseMarketData, *, inst_id: str) -> SwapBenchmarkMetrics:
    """Evaluate 1x funded long perpetual buy-and-hold on the identical hourly MTM basis."""
    if inst_id not in INSTRUMENTS:
        raise ValueError(f"Unsupported instrument: {inst_id!r}")
    t_open = market.phase_start_utc
    t_close = market.phase_end_utc
    entry_price = market.reference_price(inst_id, t_open)
    exit_price = market.reference_price(inst_id, t_close)
    trade = build_executed_trade(
        inst_id=inst_id,
        direction="long",
        fold_start_utc=t_open,
        entry_utc=t_open,
        scheduled_exit_utc=t_close,
        actual_exit_utc=t_close,
        entry_price=entry_price,
        exit_price=exit_price,
        market=market,
    )
    mtm_curve = hourly_mtm_equity_curve((trade,), market, inst_id=inst_id)
    max_dd = max_drawdown_from_curve(mtm_curve)
    rar, inf_rar = compute_risk_adjusted_return(trade.net_bp, max_dd)
    return SwapBenchmarkMetrics(
        inst_id=inst_id,
        trade=trade,
        gross_price_bp=trade.gross_price_bp,
        fee_slippage_bp=trade.fee_slippage_bp,
        funding_bp=trade.funding_bp,
        total_net_bp=trade.net_bp,
        max_drawdown_bp=max_dd,
        risk_adjusted_return=rar,
        infinite_risk_adjusted_return=inf_rar,
        mtm_curve=mtm_curve,
    )


def evaluate_buy_and_hold_by_inst(market: PhaseMarketData) -> dict[str, SwapBenchmarkMetrics]:
    return {inst: evaluate_buy_and_hold(market, inst_id=inst) for inst in INSTRUMENTS}


def evaluate_buy_and_hold_suite(market: PhaseMarketData) -> dict:
    per_swap = evaluate_buy_and_hold_by_inst(market)
    total_net = sum((per_swap[inst].total_net_bp for inst in INSTRUMENTS), Fraction(0))
    equal_mean = total_net / len(INSTRUMENTS)
    combined_curve = tuple(
        sum(points, Fraction(0))
        for points in zip(*(per_swap[inst].mtm_curve for inst in INSTRUMENTS), strict=True)
    )
    combined_dd = max_drawdown_from_curve(combined_curve)
    combined_rar, combined_inf_rar = compute_risk_adjusted_return(total_net, combined_dd)
    return {
        "swaps": {inst: per_swap[inst].to_dict() for inst in INSTRUMENTS},
        "combined": {
            "cost_assumptions": dict(COST_ASSUMPTIONS),
            "total_net_bp": float(total_net),
            "equal_weight_swap_mean_net_bp": float(equal_mean),
            "max_drawdown_bp": float(combined_dd),
            "risk_adjusted_return": float(combined_rar) if combined_rar is not None else None,
            "infinite_risk_adjusted_return": combined_inf_rar,
        },
    }


def _quantile_summary(values: Sequence[Fraction]) -> dict[str, float | None]:
    if not values:
        return {"min": None, "p05": None, "p50": None, "p95": None, "max": None, "mean": None}
    ordered = sorted(values)
    n = len(ordered)

    def pick(pct: int) -> float:
        idx = min(n - 1, max(0, (pct * (n - 1)) // 100))
        return float(ordered[idx])

    mean_val = sum(ordered, Fraction(0)) / n
    return {
        "min": float(ordered[0]),
        "p05": pick(5),
        "p50": pick(50),
        "p95": pick(95),
        "max": float(ordered[-1]),
        "mean": float(mean_val),
    }


@dataclass(frozen=True)
class CoinFlipResult:
    inst_id: str
    seed_count: int
    trade_count: int
    beaten_seeds: int
    pf_percentile: Fraction | None
    exceeds_p95: bool
    seed_pfs: tuple[tuple[Fraction | None, bool], ...]
    seed_total_net_bps: tuple[Fraction, ...]
    seed_win_loss_sums: tuple[tuple[Fraction, Fraction], ...] = ()
    cost_assumptions: Mapping[str, object] = field(default_factory=lambda: COST_ASSUMPTIONS)

    def to_dict(self) -> dict:
        finite_pfs = [pf for pf, inf in self.seed_pfs if not inf and pf is not None]
        inf_count = sum(inf for _, inf in self.seed_pfs)
        undef_count = sum((not inf and pf is None) for pf, inf in self.seed_pfs)
        return {
            "cost_assumptions": dict(self.cost_assumptions),
            "seed_count": self.seed_count,
            "trade_count": self.trade_count,
            "beaten_seeds": self.beaten_seeds,
            "pf_percentile": float(self.pf_percentile) if self.pf_percentile is not None else None,
            "exceeds_p95": self.exceeds_p95,
            "finite_pf_quantiles": _quantile_summary(finite_pfs),
            "infinite_pf_seed_count": inf_count,
            "undefined_pf_seed_count": undef_count,
            "total_net_bp_quantiles": _quantile_summary(self.seed_total_net_bps),
        }


def _trade_long_short_net_pairs(trades: Sequence[ExecutedTrade]) -> tuple[tuple[Fraction, Fraction], ...]:
    ordered = sorted(trades, key=lambda t: t.entry_utc)
    pairs = []
    for trade in ordered:
        orig_sign = 1 if trade.direction == "long" else -1
        # Unsigned (+1 long) gross price + funding edge before round-trip cost:
        long_edge = orig_sign * (trade.gross_price_bp + trade.funding_bp)
        pairs.append((long_edge - ROUND_TRIP_COST_BP, -long_edge - ROUND_TRIP_COST_BP))
    return tuple(pairs)


def evaluate_coin_flip(
    trades: Sequence[ExecutedTrade],
    *,
    inst_id: str,
    model_pf: tuple[Fraction | None, bool],
    seeds: Sequence[int] = PREDECLARED_SEEDS,
) -> CoinFlipResult:
    """Evaluate fair 50/50 direction draws over the model's exact executed trade intervals."""
    if inst_id not in INSTRUMENTS:
        raise ValueError(f"Unsupported instrument: {inst_id!r}")
    pairs = _trade_long_short_net_pairs(trades)
    seed_pfs: list[tuple[Fraction | None, bool]] = []
    seed_totals: list[Fraction] = []
    seed_wl: list[tuple[Fraction, Fraction]] = []
    beaten = 0

    for seed in seeds:
        rng = _seed_rng(seed, inst_id)
        wins = Fraction(0)
        losses = Fraction(0)
        for net_long, net_short in pairs:
            val = net_long if rng.getrandbits(1) == 0 else net_short
            if val > 0:
                wins += val
            elif val < 0:
                losses -= val
        total_net = wins - losses
        if wins == 0 and losses == 0:
            pf_pair: tuple[Fraction | None, bool] = (None, False)
        elif losses == 0:
            pf_pair = (None, True)
        elif wins == 0:
            pf_pair = (Fraction(0), False)
        else:
            pf_pair = (wins / losses, False)
        seed_pfs.append(pf_pair)
        seed_totals.append(total_net)
        seed_wl.append((wins, losses))
        if compare_profit_factors(model_pf, pf_pair) > 0:
            beaten += 1

    seed_count = len(seeds)
    percentile = Fraction(100 * beaten, seed_count) if seed_count > 0 else None
    return CoinFlipResult(
        inst_id=inst_id,
        seed_count=seed_count,
        trade_count=len(pairs),
        beaten_seeds=beaten,
        pf_percentile=percentile,
        exceeds_p95=exceeds_coin_flip_p95(beaten_seeds=beaten, seed_count=seed_count),
        seed_pfs=tuple(seed_pfs),
        seed_total_net_bps=tuple(seed_totals),
        seed_win_loss_sums=tuple(seed_wl),
    )


def evaluate_combined_coin_flip(
    per_swap: Mapping[str, CoinFlipResult],
    *,
    model_combined_pf: tuple[Fraction | None, bool],
) -> CoinFlipResult:
    """Pair (seed, BTC-USDT-SWAP) with (seed, ETH-USDT-SWAP) per seed for combined reporting only."""
    btc = per_swap["BTC-USDT-SWAP"]
    eth = per_swap["ETH-USDT-SWAP"]
    if btc.seed_count != eth.seed_count or len(btc.seed_win_loss_sums) != len(eth.seed_win_loss_sums):
        raise ValueError("Mismatched per-swap coin-flip seed lengths")

    seed_pfs: list[tuple[Fraction | None, bool]] = []
    seed_totals: list[Fraction] = []
    seed_wl: list[tuple[Fraction, Fraction]] = []
    beaten = 0

    for (b_wins, b_losses), (e_wins, e_losses) in zip(
        btc.seed_win_loss_sums, eth.seed_win_loss_sums, strict=True
    ):
        wins = b_wins + e_wins
        losses = b_losses + e_losses
        total_net = wins - losses
        if wins == 0 and losses == 0:
            pf_pair: tuple[Fraction | None, bool] = (None, False)
        elif losses == 0:
            pf_pair = (None, True)
        elif wins == 0:
            pf_pair = (Fraction(0), False)
        else:
            pf_pair = (wins / losses, False)
        seed_pfs.append(pf_pair)
        seed_totals.append(total_net)
        seed_wl.append((wins, losses))
        if compare_profit_factors(model_combined_pf, pf_pair) > 0:
            beaten += 1

    seed_count = btc.seed_count
    percentile = Fraction(100 * beaten, seed_count) if seed_count > 0 else None
    return CoinFlipResult(
        inst_id="COMBINED",
        seed_count=seed_count,
        trade_count=btc.trade_count + eth.trade_count,
        beaten_seeds=beaten,
        pf_percentile=percentile,
        exceeds_p95=exceeds_coin_flip_p95(beaten_seeds=beaten, seed_count=seed_count),
        seed_pfs=tuple(seed_pfs),
        seed_total_net_bps=tuple(seed_totals),
        seed_win_loss_sums=tuple(seed_wl),
    )
