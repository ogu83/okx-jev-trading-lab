"""Exact Fraction metrics, hourly mark-to-market drawdown, and risk-adjusted return gates."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from fractions import Fraction
from types import MappingProxyType

from okx_lab.signal_dataset.inputs import HOUR, INSTRUMENTS

from .engine import (
    ADVERSE_SLIPPAGE_BP_PER_FILL,
    BP_SCALE,
    FILL_COST_BP,
    ROUND_TRIP_COST_BP,
    TAKER_FEE_BP_PER_FILL,
    ExecutedTrade,
    PhaseMarketData,
    SwapSimulationResult,
)

COST_ASSUMPTIONS = MappingProxyType({
    "taker_fee_bp_per_fill": TAKER_FEE_BP_PER_FILL,
    "adverse_slippage_bp_per_fill": ADVERSE_SLIPPAGE_BP_PER_FILL,
    "round_trip_cost_bp": int(ROUND_TRIP_COST_BP),
    "funding_rule": "actual settlement_time in (entry_utc, actual_exit_utc]",
    "leverage": 1,
    "notional": "1x fixed unit notional per trade",
})


def compute_profit_factor(net_bps: Sequence[Fraction]) -> tuple[Fraction | None, bool]:
    """Return (exact_pf, infinite_profit_factor) using exact rational sums."""
    wins = sum((val for val in net_bps if val > 0), Fraction(0))
    losses = sum((-val for val in net_bps if val < 0), Fraction(0))
    if wins == 0 and losses == 0:
        return None, False
    if losses == 0:
        return None, True
    if wins == 0:
        return Fraction(0), False
    return wins / losses, False


def compare_profit_factors(
    left: tuple[Fraction | None, bool], right: tuple[Fraction | None, bool]
) -> int:
    """Compare two (pf, is_infinite) pairs; undefined (None, False) ranks lowest."""
    left_pf, left_inf = left
    right_pf, right_inf = right
    left_defined = left_inf or left_pf is not None
    right_defined = right_inf or right_pf is not None
    if not left_defined and not right_defined:
        return 0
    if not left_defined:
        return -1
    if not right_defined:
        return 1
    if left_inf and right_inf:
        return 0
    if left_inf:
        return 1
    if right_inf:
        return -1
    assert left_pf is not None and right_pf is not None
    return (left_pf > right_pf) - (left_pf < right_pf)


def max_drawdown_from_curve(curve: Sequence[Fraction]) -> Fraction:
    if not curve:
        return Fraction(0)
    peak = curve[0]
    max_dd = Fraction(0)
    for value in curve:
        if value > peak:
            peak = value
        dd = peak - value
        if dd > max_dd:
            max_dd = dd
    return max_dd


def closed_trade_max_drawdown(trades: Sequence[ExecutedTrade]) -> Fraction:
    """Secondary diagnostic: peak-to-trough drop on closed-trade net_bp aggregated by exit instant."""
    if not trades:
        return Fraction(0)
    by_exit: dict[datetime, Fraction] = {}
    for trade in trades:
        by_exit[trade.actual_exit_utc] = by_exit.get(trade.actual_exit_utc, Fraction(0)) + trade.net_bp
    cumulative = Fraction(0)
    curve = [cumulative]
    for ts in sorted(by_exit):
        cumulative += by_exit[ts]
        curve.append(cumulative)
    return max_drawdown_from_curve(curve)


def hourly_mtm_equity_curve(
    trades: Sequence[ExecutedTrade],
    market: PhaseMarketData,
    *,
    inst_id: str,
) -> tuple[Fraction, ...]:
    """Primary hourly mark-to-market equity curve over [phase_start_utc, phase_end_utc].

    Starts with a pre-phase 0 bp anchor, marks flat hours at realized closed PnL, charges 7 bp
    at entry and 7 bp at exit, settles funding at actual settlement timestamps, marks open
    positions at each unmasked hourly reference price P(T), and carries the last mark across
    masked hours.
    """
    ordered = sorted(trades, key=lambda t: t.entry_utc)
    for prev, curr in zip(ordered, ordered[1:]):
        if prev.actual_exit_utc > curr.entry_utc:
            raise ValueError(f"Overlapping trades detected on {inst_id}")

    steps = (market.phase_end_utc - market.phase_start_utc) // HOUR
    curve: list[Fraction] = [Fraction(0)]
    last_mark = Fraction(0)
    realized_closed_bp = Fraction(0)
    idx = 0

    for step in range(steps + 1):
        ts = market.phase_start_utc + step * HOUR
        while idx < len(ordered) and ordered[idx].actual_exit_utc <= ts:
            realized_closed_bp += ordered[idx].net_bp
            idx += 1

        active = ordered[idx] if idx < len(ordered) and ordered[idx].entry_utc <= ts else None
        if active is None:
            mark = realized_closed_bp
        else:
            bar = market.reference_bar(inst_id, ts)
            if bar is None or bar.is_masked:
                mark = last_mark
            else:
                sign = 1 if active.direction == "long" else -1
                p_entry = Fraction(active.entry_price)
                p_now = Fraction(bar.close)
                unrealized_bp = BP_SCALE * sign * (p_now - p_entry) / p_entry
                settled = market.funding_in_interval(inst_id, active.entry_utc, ts)
                settled_funding_bp = -BP_SCALE * sign * sum(
                    (Fraction(ev.realized_rate) for ev in settled), Fraction(0)
                )
                mark = realized_closed_bp + unrealized_bp - FILL_COST_BP + settled_funding_bp

        last_mark = mark
        curve.append(mark)

    return tuple(curve)


def compute_risk_adjusted_return(
    total_net_bp: Fraction, max_drawdown_bp: Fraction
) -> tuple[Fraction | None, bool]:
    """Return (ratio, is_infinite) for total_net_bp / max_drawdown_bp."""
    if max_drawdown_bp < 0:
        raise ValueError("max_drawdown_bp must be non-negative")
    if max_drawdown_bp == 0:
        if total_net_bp > 0:
            return None, True
        return Fraction(0), False
    return total_net_bp / max_drawdown_bp, False


def beats_buy_and_hold_risk_adjusted(
    *,
    model_total_bp: Fraction,
    model_dd_bp: Fraction,
    benchmark_total_bp: Fraction,
    benchmark_dd_bp: Fraction,
) -> bool:
    """Exact per-swap risk-adjusted comparison against funded long buy-and-hold."""
    if model_total_bp <= 0:
        return False
    model_rar, model_inf = compute_risk_adjusted_return(model_total_bp, model_dd_bp)
    bench_rar, bench_inf = compute_risk_adjusted_return(benchmark_total_bp, benchmark_dd_bp)
    if model_inf:
        if bench_inf:
            return model_total_bp > benchmark_total_bp
        return True
    if bench_inf:
        return False
    assert model_rar is not None and bench_rar is not None
    return model_rar > bench_rar


@dataclass(frozen=True)
class FoldMetric:
    fold_start_utc: datetime
    trade_count: int
    total_net_bp: Fraction
    net_pf: Fraction | None
    infinite_profit_factor: bool

    def to_dict(self) -> dict:
        return {
            "fold_start_utc": self.fold_start_utc.isoformat(),
            "trade_count": self.trade_count,
            "total_net_bp": float(self.total_net_bp),
            "net_pf": float(self.net_pf) if self.net_pf is not None else None,
            "infinite_profit_factor": self.infinite_profit_factor,
        }


@dataclass(frozen=True)
class SwapMetrics:
    inst_id: str
    trade_count: int
    net_pf: Fraction | None
    infinite_profit_factor: bool
    total_net_bp: Fraction
    mean_net_bp: Fraction | None
    max_drawdown_bp: Fraction
    closed_trade_max_drawdown_bp: Fraction
    risk_adjusted_return: Fraction | None
    infinite_risk_adjusted_return: bool
    positive_fold_share: Fraction | None
    per_fold: tuple[FoldMetric, ...]
    mtm_curve: tuple[Fraction, ...]
    ignored_in_position: int
    halt_blocked_entries: int
    halt_extended_exits: int
    horizon_exceeds_phase_end: int
    cost_assumptions: Mapping[str, object] = field(default_factory=lambda: COST_ASSUMPTIONS)

    def to_dict(self) -> dict:
        return {
            "cost_assumptions": dict(self.cost_assumptions),
            "trade_count": self.trade_count,
            "net_pf": float(self.net_pf) if self.net_pf is not None else None,
            "infinite_profit_factor": self.infinite_profit_factor,
            "total_net_bp": float(self.total_net_bp),
            "mean_net_bp": float(self.mean_net_bp) if self.mean_net_bp is not None else None,
            "max_drawdown_bp": float(self.max_drawdown_bp),
            "closed_trade_max_drawdown_bp": float(self.closed_trade_max_drawdown_bp),
            "risk_adjusted_return": (
                float(self.risk_adjusted_return) if self.risk_adjusted_return is not None else None
            ),
            "infinite_risk_adjusted_return": self.infinite_risk_adjusted_return,
            "positive_fold_share": (
                float(self.positive_fold_share) if self.positive_fold_share is not None else None
            ),
            "per_fold_net_pf": [fold.to_dict() for fold in self.per_fold],
            "diagnostics": {
                "ignored_in_position": self.ignored_in_position,
                "halt_blocked_entries": self.halt_blocked_entries,
                "halt_extended_exits": self.halt_extended_exits,
                "horizon_exceeds_phase_end": self.horizon_exceeds_phase_end,
            },
        }


@dataclass(frozen=True)
class CombinedMetrics:
    trade_count: int
    net_pf: Fraction | None
    infinite_profit_factor: bool
    total_net_bp: Fraction
    equal_weight_swap_mean_net_bp: Fraction
    mean_net_bp: Fraction | None
    max_drawdown_bp: Fraction
    closed_trade_max_drawdown_bp: Fraction
    risk_adjusted_return: Fraction | None
    infinite_risk_adjusted_return: bool
    positive_fold_share: Fraction | None
    per_fold: tuple[FoldMetric, ...]
    cost_assumptions: Mapping[str, object] = field(default_factory=lambda: COST_ASSUMPTIONS)

    def to_dict(self) -> dict:
        return {
            "cost_assumptions": dict(self.cost_assumptions),
            "trade_count": self.trade_count,
            "net_pf": float(self.net_pf) if self.net_pf is not None else None,
            "infinite_profit_factor": self.infinite_profit_factor,
            "total_net_bp": float(self.total_net_bp),
            "equal_weight_swap_mean_net_bp": float(self.equal_weight_swap_mean_net_bp),
            "mean_net_bp": float(self.mean_net_bp) if self.mean_net_bp is not None else None,
            "max_drawdown_bp": float(self.max_drawdown_bp),
            "closed_trade_max_drawdown_bp": float(self.closed_trade_max_drawdown_bp),
            "risk_adjusted_return": (
                float(self.risk_adjusted_return) if self.risk_adjusted_return is not None else None
            ),
            "infinite_risk_adjusted_return": self.infinite_risk_adjusted_return,
            "positive_fold_share": (
                float(self.positive_fold_share) if self.positive_fold_share is not None else None
            ),
            "per_fold_net_pf": [fold.to_dict() for fold in self.per_fold],
        }


def _summarize_folds(
    trades: Sequence[ExecutedTrade], fold_starts: Sequence[datetime]
) -> tuple[tuple[FoldMetric, ...], Fraction | None]:
    ordered_folds = tuple(sorted(set(fold_starts)))
    by_fold: dict[datetime, list[Fraction]] = {fold: [] for fold in ordered_folds}
    for trade in trades:
        by_fold.setdefault(trade.fold_start_utc, []).append(trade.net_bp)

    fold_metrics: list[FoldMetric] = []
    positive_count = 0
    for fold in sorted(by_fold):
        vals = by_fold[fold]
        total = sum(vals, Fraction(0))
        if total > 0:
            positive_count += 1
        pf, inf_pf = compute_profit_factor(vals)
        fold_metrics.append(FoldMetric(fold, len(vals), total, pf, inf_pf))

    share = Fraction(positive_count, len(fold_metrics)) if fold_metrics else None
    return tuple(fold_metrics), share


def summarize_swap_simulation(
    sim: SwapSimulationResult,
    market: PhaseMarketData,
    *,
    fold_starts: Sequence[datetime],
) -> SwapMetrics:
    net_bps = [t.net_bp for t in sim.trades]
    total_net = sum(net_bps, Fraction(0))
    mean_net = total_net / len(net_bps) if net_bps else None
    pf, inf_pf = compute_profit_factor(net_bps)
    mtm_curve = hourly_mtm_equity_curve(sim.trades, market, inst_id=sim.inst_id)
    mtm_dd = max_drawdown_from_curve(mtm_curve)
    closed_dd = closed_trade_max_drawdown(sim.trades)
    rar, inf_rar = compute_risk_adjusted_return(total_net, mtm_dd)
    per_fold, pos_share = _summarize_folds(sim.trades, fold_starts)
    return SwapMetrics(
        inst_id=sim.inst_id,
        trade_count=len(sim.trades),
        net_pf=pf,
        infinite_profit_factor=inf_pf,
        total_net_bp=total_net,
        mean_net_bp=mean_net,
        max_drawdown_bp=mtm_dd,
        closed_trade_max_drawdown_bp=closed_dd,
        risk_adjusted_return=rar,
        infinite_risk_adjusted_return=inf_rar,
        positive_fold_share=pos_share,
        per_fold=per_fold,
        mtm_curve=mtm_curve,
        ignored_in_position=sim.ignored_in_position,
        halt_blocked_entries=sim.halt_blocked_entries,
        halt_extended_exits=sim.halt_extended_exits,
        horizon_exceeds_phase_end=sim.horizon_exceeds_phase_end,
    )


def summarize_combined_simulation(
    by_inst: Mapping[str, SwapSimulationResult],
    swap_metrics: Mapping[str, SwapMetrics],
    *,
    fold_starts: Sequence[datetime],
) -> CombinedMetrics:
    pooled_trades = [t for inst in INSTRUMENTS for t in by_inst[inst].trades]
    net_bps = [t.net_bp for t in pooled_trades]
    total_net = sum(net_bps, Fraction(0))
    equal_mean_net = sum((swap_metrics[inst].total_net_bp for inst in INSTRUMENTS), Fraction(0)) / len(
        INSTRUMENTS
    )
    mean_net = total_net / len(net_bps) if net_bps else None
    pf, inf_pf = compute_profit_factor(net_bps)
    curves = [swap_metrics[inst].mtm_curve for inst in INSTRUMENTS]
    combined_curve = tuple(sum(points, Fraction(0)) for points in zip(*curves, strict=True))
    mtm_dd = max_drawdown_from_curve(combined_curve)
    closed_dd = closed_trade_max_drawdown(pooled_trades)
    rar, inf_rar = compute_risk_adjusted_return(total_net, mtm_dd)
    per_fold, pos_share = _summarize_folds(pooled_trades, fold_starts)
    return CombinedMetrics(
        trade_count=len(pooled_trades),
        net_pf=pf,
        infinite_profit_factor=inf_pf,
        total_net_bp=total_net,
        equal_weight_swap_mean_net_bp=equal_mean_net,
        mean_net_bp=mean_net,
        max_drawdown_bp=mtm_dd,
        closed_trade_max_drawdown_bp=closed_dd,
        risk_adjusted_return=rar,
        infinite_risk_adjusted_return=inf_rar,
        positive_fold_share=pos_share,
        per_fold=per_fold,
    )


def compute_maker_sensitivity(
    trades: Sequence[ExecutedTrade],
    *,
    maker_fee_bp_per_fill: int = 2,
    adverse_slippage_bp_per_fill: int = 2,
) -> dict:
    """Labeled sensitivity only: excluded from qualification, selection, and gates."""
    rt_cost = Fraction(2 * (maker_fee_bp_per_fill + adverse_slippage_bp_per_fill))
    adjusted = [t.gross_price_bp - rt_cost + t.funding_bp for t in trades]
    total_net = sum(adjusted, Fraction(0))
    pf, inf_pf = compute_profit_factor(adjusted)
    return {
        "sensitivity_only": True,
        "caveat": (
            "Informational sensitivity only; Stage 1 lacks historical L2 order-book depth to validate "
            "passive maker fills. Excluded from selection and all gates."
        ),
        "cost_assumptions": {
            "maker_fee_bp_per_fill": maker_fee_bp_per_fill,
            "adverse_slippage_bp_per_fill": adverse_slippage_bp_per_fill,
            "round_trip_cost_bp": int(rt_cost),
            "funding_rule": "actual settlement_time in (entry_utc, actual_exit_utc]",
            "leverage": 1,
            "notional": "1x fixed unit notional per trade",
        },
        "trade_count": len(adjusted),
        "total_net_bp": float(total_net),
        "mean_net_bp": float(total_net / len(adjusted)) if adjusted else None,
        "net_pf": float(pf) if pf is not None else None,
        "infinite_profit_factor": inf_pf,
    }
