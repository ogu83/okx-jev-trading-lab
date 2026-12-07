"""Funded long perpetual buy-and-hold and predeclared 1,000-seed coin-flip benchmarks."""

from __future__ import annotations

import functools
import hashlib
import math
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
    ScaledCurve,
    compute_risk_adjusted_return,
    hourly_mtm_scaled_curve,
    max_drawdown_of_scaled_curves,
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
    scaled_mtm_curve: ScaledCurve
    cost_assumptions: Mapping[str, object] = field(default_factory=lambda: COST_ASSUMPTIONS)

    @property
    def mtm_curve(self) -> tuple[Fraction, ...]:
        return self.scaled_mtm_curve.to_fractions()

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
    scaled_curve = hourly_mtm_scaled_curve((trade,), market, inst_id=inst_id)
    max_dd = scaled_curve.max_drawdown_bp()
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
        scaled_mtm_curve=scaled_curve,
    )


def evaluate_buy_and_hold_by_inst(market: PhaseMarketData) -> dict[str, SwapBenchmarkMetrics]:
    return {inst: evaluate_buy_and_hold(market, inst_id=inst) for inst in INSTRUMENTS}


def evaluate_buy_and_hold_suite(market: PhaseMarketData) -> dict:
    per_swap = evaluate_buy_and_hold_by_inst(market)
    total_net = sum((per_swap[inst].total_net_bp for inst in INSTRUMENTS), Fraction(0))
    equal_mean = total_net / len(INSTRUMENTS)
    combined_dd = max_drawdown_of_scaled_curves([per_swap[inst].scaled_mtm_curve for inst in INSTRUMENTS])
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


def _pf_pair_from_ints(wins: int, losses: int) -> tuple[Fraction | None, bool]:
    if wins == 0 and losses == 0:
        return (None, False)
    if losses == 0:
        return (None, True)
    if wins == 0:
        return (Fraction(0), False)
    return (Fraction(wins, losses), False)


def _model_beats_scaled_seed_pf(
    model_pf: tuple[Fraction | None, bool], wins: int, losses: int
) -> bool:
    """Exact comparison via integer cross-multiplication without per-seed GCD normalization."""
    m_val, m_inf = model_pf
    m_defined = m_inf or m_val is not None
    if not m_defined:
        return False
    seed_defined = wins > 0 or losses > 0
    if not seed_defined:
        return True
    seed_inf = losses == 0 and wins > 0
    if m_inf:
        return not seed_inf
    if seed_inf:
        return False
    assert m_val is not None
    return m_val.numerator * losses > m_val.denominator * wins


def _compare_wl_ratios(left: tuple[int, int], right: tuple[int, int]) -> int:
    lhs = left[0] * right[1]
    rhs = right[0] * left[1]
    return (lhs > rhs) - (lhs < rhs)


def _scaled_total_quantiles_to_dict(totals: Sequence[int], scale: int) -> dict[str, float | None]:
    if not totals:
        return {"min": None, "p05": None, "p50": None, "p95": None, "max": None, "mean": None}
    ordered = sorted(totals)
    n = len(ordered)

    def pick(pct: int) -> float:
        idx = min(n - 1, max(0, (pct * (n - 1)) // 100))
        return ordered[idx] / scale

    return {
        "min": ordered[0] / scale,
        "p05": pick(5),
        "p50": pick(50),
        "p95": pick(95),
        "max": ordered[-1] / scale,
        "mean": sum(ordered) / (scale * n),
    }


def _compare_annotated_wl(left: tuple[float, int, int], right: tuple[float, int, int]) -> int:
    if abs(left[0] - right[0]) > 1e-12:
        return 1 if left[0] > right[0] else -1
    lhs = left[1] * right[2]
    rhs = right[1] * left[2]
    return (lhs > rhs) - (lhs < rhs)


def _finite_pf_quantiles_to_dict(pairs: Sequence[tuple[int, int]]) -> dict[str, float | None]:
    if not pairs:
        return {"min": None, "p05": None, "p50": None, "p95": None, "max": None, "mean": None}
    annotated = [(w / l, w, l) for w, l in pairs]
    ordered = sorted(annotated, key=functools.cmp_to_key(_compare_annotated_wl))
    n = len(ordered)

    def pick(pct: int) -> float:
        idx = min(n - 1, max(0, (pct * (n - 1)) // 100))
        return ordered[idx][0]

    return {
        "min": ordered[0][0],
        "p05": pick(5),
        "p50": pick(50),
        "p95": pick(95),
        "max": ordered[-1][0],
        "mean": math.fsum(item[0] for item in ordered) / n,
    }


@dataclass(frozen=True)
class CoinFlipResult:
    inst_id: str
    seed_count: int
    trade_count: int
    beaten_seeds: int
    pf_percentile: Fraction | None
    exceeds_p95: bool
    scaled_denominator: int
    scaled_wins: tuple[int, ...]
    scaled_losses: tuple[int, ...]
    cost_assumptions: Mapping[str, object] = field(default_factory=lambda: COST_ASSUMPTIONS)

    @property
    def seed_pfs(self) -> tuple[tuple[Fraction | None, bool], ...]:
        return tuple(
            _pf_pair_from_ints(w, l)
            for w, l in zip(self.scaled_wins, self.scaled_losses, strict=True)
        )

    @property
    def seed_total_net_bps(self) -> tuple[Fraction, ...]:
        return tuple(
            Fraction(w - l, self.scaled_denominator)
            for w, l in zip(self.scaled_wins, self.scaled_losses, strict=True)
        )

    def to_dict(self) -> dict:
        finite_pairs = [
            (w, l) for w, l in zip(self.scaled_wins, self.scaled_losses, strict=True) if l > 0
        ]
        inf_count = sum(
            (w > 0 and l == 0) for w, l in zip(self.scaled_wins, self.scaled_losses, strict=True)
        )
        undef_count = sum(
            (w == 0 and l == 0) for w, l in zip(self.scaled_wins, self.scaled_losses, strict=True)
        )
        totals_int = [w - l for w, l in zip(self.scaled_wins, self.scaled_losses, strict=True)]
        return {
            "cost_assumptions": dict(self.cost_assumptions),
            "seed_count": self.seed_count,
            "trade_count": self.trade_count,
            "beaten_seeds": self.beaten_seeds,
            "pf_percentile": float(self.pf_percentile) if self.pf_percentile is not None else None,
            "exceeds_p95": self.exceeds_p95,
            "finite_pf_quantiles": _finite_pf_quantiles_to_dict(finite_pairs),
            "infinite_pf_seed_count": inf_count,
            "undefined_pf_seed_count": undef_count,
            "total_net_bp_quantiles": _scaled_total_quantiles_to_dict(
                totals_int, self.scaled_denominator
            ),
        }


def _trade_long_short_net_pairs(trades: Sequence[ExecutedTrade]) -> tuple[tuple[Fraction, Fraction], ...]:
    ordered = sorted(trades, key=lambda t: t.entry_utc)
    pairs = []
    for trade in ordered:
        orig_sign = 1 if trade.direction == "long" else -1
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
    """Evaluate fair 50/50 direction draws over the model's exact executed trade intervals.

    All sums and PF comparisons are exact: every per-trade net is scaled by one common denominator
    D = lcm(denominators) so per-seed accumulation and PF comparisons use plain Python integers.
    """
    if inst_id not in INSTRUMENTS:
        raise ValueError(f"Unsupported instrument: {inst_id!r}")
    pairs = _trade_long_short_net_pairs(trades)
    denominators = {value.denominator for pair in pairs for value in pair}
    scale = math.lcm(*denominators) if denominators else 1
    mult_by_d = {d: scale // d for d in denominators}
    scaled = [
        (nl.numerator * mult_by_d[nl.denominator], ns.numerator * mult_by_d[ns.denominator])
        for nl, ns in pairs
    ]
    wins_all: list[int] = []
    losses_all: list[int] = []
    beaten = 0

    for seed in seeds:
        rng = _seed_rng(seed, inst_id)
        wins = 0
        losses = 0
        for net_long, net_short in scaled:
            val = net_long if rng.getrandbits(1) == 0 else net_short
            if val > 0:
                wins += val
            elif val < 0:
                losses -= val
        wins_all.append(wins)
        losses_all.append(losses)
        if _model_beats_scaled_seed_pf(model_pf, wins, losses):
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
        scaled_denominator=scale,
        scaled_wins=tuple(wins_all),
        scaled_losses=tuple(losses_all),
    )


def evaluate_combined_coin_flip(
    per_swap: Mapping[str, CoinFlipResult],
    *,
    model_combined_pf: tuple[Fraction | None, bool],
) -> CoinFlipResult:
    """Pair (seed, BTC-USDT-SWAP) with (seed, ETH-USDT-SWAP) per seed for combined reporting only."""
    btc = per_swap["BTC-USDT-SWAP"]
    eth = per_swap["ETH-USDT-SWAP"]
    if btc.seed_count != eth.seed_count or len(btc.scaled_wins) != len(eth.scaled_wins):
        raise ValueError("Mismatched per-swap coin-flip seed lengths")

    scale = math.lcm(btc.scaled_denominator, eth.scaled_denominator)
    btc_mult = scale // btc.scaled_denominator
    eth_mult = scale // eth.scaled_denominator
    wins_all: list[int] = []
    losses_all: list[int] = []
    beaten = 0

    for b_w, b_l, e_w, e_l in zip(
        btc.scaled_wins, btc.scaled_losses, eth.scaled_wins, eth.scaled_losses, strict=True
    ):
        wins = b_w * btc_mult + e_w * eth_mult
        losses = b_l * btc_mult + e_l * eth_mult
        wins_all.append(wins)
        losses_all.append(losses)
        if _model_beats_scaled_seed_pf(model_combined_pf, wins, losses):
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
        scaled_denominator=scale,
        scaled_wins=tuple(wins_all),
        scaled_losses=tuple(losses_all),
    )
