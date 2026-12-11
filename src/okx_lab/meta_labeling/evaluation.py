"""Development-only execution, benchmarks and frozen grid selection."""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, localcontext
from fractions import Fraction

from okx_lab.direction_model.splits import DEV_START, HOLDOUT_START
from okx_lab.market_data.instruments import INSTRUMENTS
from okx_lab.signal_dataset.inputs import HOUR, Hour, Inputs
from okx_lab.strategy_evaluation.benchmarks import evaluate_buy_and_hold_by_inst, evaluate_coin_flip
from okx_lab.strategy_evaluation.engine import (
    CandleBar, ExecutedTrade, FundingEvent, PhaseMarketData, build_development_market_data, build_executed_trade,
)
from okx_lab.strategy_evaluation.metrics import (
    COST_ASSUMPTIONS, compare_profit_factors, compute_profit_factor, compute_risk_adjusted_return,
    exact_sum, hourly_mtm_scaled_curve,
)

from .barriers import BARRIERS, Barrier, ExitReason, resolve_label
from .model import DELTAS, Prediction, PredictionRun, take_trade
from .primary import RETURN_FEATURES

MIN_TRADES = 200
PF_THRESHOLD = Fraction(6, 5)
EXIT_REASONS = ("take_profit", "stop_loss", "time_limit", "time_limit_halt_extended")


@dataclass(frozen=True)
class BarrierTrade(ExecutedTrade):
    exit_reason: ExitReason


@dataclass(frozen=True)
class SwapScore:
    trade_count: int
    profit_factor: tuple[Fraction | None, bool]
    total_net_bp: Fraction
    max_drawdown_bp: Fraction

    def to_dict(self) -> dict:
        pf, pf_infinite = self.profit_factor
        rar, rar_infinite = compute_risk_adjusted_return(self.total_net_bp, self.max_drawdown_bp)
        return {
            "trade_count": self.trade_count, "net_pf": float(pf) if pf is not None else None,
            "infinite_profit_factor": pf_infinite, "total_net_bp": float(self.total_net_bp),
            "max_drawdown_bp": float(self.max_drawdown_bp),
            "risk_adjusted_return": float(rar) if rar is not None else None,
            "infinite_risk_adjusted_return": rar_infinite,
        }


@dataclass(frozen=True)
class Cell:
    rule: str
    barrier: str
    delta: Decimal

    def to_dict(self) -> dict[str, str]:
        return {"rule": self.rule, "barrier": self.barrier, "delta": str(self.delta)}


@dataclass(frozen=True)
class Candidate:
    cell: Cell
    scores: Mapping[str, SwapScore]
    checks: Mapping[str, Mapping[str, bool]]

    @property
    def qualifies(self) -> bool:
        return all(
            self.scores[inst].trade_count >= MIN_TRADES and _defined(self.scores[inst].profit_factor)
            for inst in INSTRUMENTS
        )

    @property
    def rank(self) -> tuple:
        pf_pairs = [self.scores[inst].profit_factor for inst in INSTRUMENTS]
        infinite = any(is_infinite for _, is_infinite in pf_pairs)
        mean = Fraction(0) if infinite else sum(pf for pf, _ in pf_pairs) / len(INSTRUMENTS)
        return (
            infinite, mean, self.cell.delta, -BARRIERS[self.cell.barrier].max_hold,
            -tuple(RETURN_FEATURES).index(self.cell.rule),
        )


def _defined(pair: tuple[Fraction | None, bool]) -> bool:
    return pair[1] or pair[0] is not None


def build_market(inputs: Inputs, *, phase_end_utc: datetime) -> PhaseMarketData:
    if not DEV_START < phase_end_utc <= HOLDOUT_START:
        raise ValueError("Market exceeds the development wall")
    candles = (
        CandleBar(inst, hour.bar_open_utc, hour.decision_utc, hour.ohlc[3], hour.masked)
        for inst in INSTRUMENTS for hour in inputs.hours[inst]
        if DEV_START - HOUR <= hour.bar_open_utc < phase_end_utc and hour.ohlc is not None
    )
    funding = (
        FundingEvent(inst, event.settlement_time, event.realized_rate)
        for inst in INSTRUMENTS for event in inputs.funding[inst]
        if DEV_START < event.settlement_time <= phase_end_utc
    )
    return build_development_market_data(candles, funding, phase_end_utc=phase_end_utc)


def _exact_decimal(price: Fraction) -> Decimal:
    # Decimal snapshot prices times a float64 rational have only 2 and 5 in the denominator.
    with localcontext() as context:
        context.prec = len(str(abs(price.numerator))) + price.denominator.bit_length()
        return Decimal(price.numerator) / Decimal(price.denominator)


def execute(
    predictions: Sequence[Prediction],
    hours: Sequence[Hour],
    market: PhaseMarketData,
    barrier: Barrier,
    *,
    delta: Decimal | None,
) -> tuple[BarrierTrade, ...]:
    """Build one independent position book. A null delta runs the primary alone."""
    by_open = {hour.bar_open_utc: hour for hour in hours}
    trades = []
    seen = set()
    for prediction in sorted(predictions, key=lambda row: row.opportunity.entry.decision_utc):
        op = prediction.opportunity
        entry = op.entry
        stamp = entry.decision_utc
        if stamp in seen or not market.phase_start_utc <= stamp < market.phase_end_utc:
            raise ValueError("Duplicate decision or decision outside development phase")
        seen.add(stamp)
        if trades and stamp < trades[-1].actual_exit_utc:
            continue
        if delta is not None and not take_trade(prediction.probability, prediction.base_rate, delta):
            continue
        outcome = resolve_label(
            entry=entry, side=op.side, volatility=op.features["realized_volatility_24h"],
            barrier=barrier, hours=by_open, phase_end_utc=market.phase_end_utc,
        )
        if outcome is None:
            continue
        # The fill is due on the touched bar for an early barrier exit.
        scheduled = min(stamp + barrier.max_hold, outcome.label_end_utc)
        trade = build_executed_trade(
            inst_id=entry.inst_id, direction="long" if op.side == 1 else "short",
            fold_start_utc=prediction.fold_start_utc, entry_utc=stamp,
            scheduled_exit_utc=scheduled, actual_exit_utc=outcome.label_end_utc,
            entry_price=entry.ohlc[3], exit_price=_exact_decimal(outcome.exit_price), market=market,
        )
        trades.append(BarrierTrade(**vars(trade), exit_reason=outcome.exit_reason))
    return tuple(trades)


def summarize(trades: Sequence[ExecutedTrade], market: PhaseMarketData, inst: str) -> SwapScore:
    nets = [trade.net_bp for trade in trades]
    return SwapScore(
        len(trades), compute_profit_factor(nets), exact_sum(nets),
        hourly_mtm_scaled_curve(trades, market, inst_id=inst).max_drawdown_bp(),
    )


def _trade_details(trades: Sequence[BarrierTrade], score: SwapScore) -> dict:
    gross_pf, gross_infinite = compute_profit_factor([trade.gross_price_bp for trade in trades])
    exit_counts = Counter(trade.exit_reason for trade in trades)
    return {
        **score.to_dict(),
        "gross_pf": float(gross_pf) if gross_pf is not None else None,
        "infinite_gross_profit_factor": gross_infinite,
        "funding_bp": float(exact_sum([trade.funding_bp for trade in trades])),
        "exit_counts": {reason: exit_counts[reason] for reason in EXIT_REASONS},
    }


def gate_checks(
    filtered: SwapScore,
    primary: SwapScore,
    *,
    buy_hold_net: Fraction,
    buy_hold_dd: Fraction,
    beaten_seeds: int,
) -> dict[str, bool]:
    filtered_rar = compute_risk_adjusted_return(filtered.total_net_bp, filtered.max_drawdown_bp)
    benchmark_rar = compute_risk_adjusted_return(buy_hold_net, buy_hold_dd)
    return {
        "net_pf": compare_profit_factors(filtered.profit_factor, (PF_THRESHOLD, False)) > 0,
        "buy_and_hold": filtered.total_net_bp > 0 and compare_profit_factors(filtered_rar, benchmark_rar) > 0,
        "coin_flip": beaten_seeds >= 951,
        "primary_alone": _defined(primary.profit_factor) and (
            compare_profit_factors(filtered.profit_factor, primary.profit_factor) > 0
        ),
    }


def select_candidate(candidates: Sequence[Candidate]) -> tuple[Candidate | None, str]:
    chosen = max((candidate for candidate in candidates if candidate.qualifies), key=lambda candidate: candidate.rank,
                 default=None)
    if chosen is None:
        return None, "INCONCLUSIVE"
    passed = all(all(chosen.checks[inst].values()) for inst in INSTRUMENTS)
    return chosen, "ELIGIBLE" if passed else "ROUND_FAIL"


def evaluate_grid(run: PredictionRun, inputs: Inputs) -> dict:
    phase_end = datetime.fromisoformat(run.manifest["phase_end_utc"])
    market = build_market(inputs, phase_end_utc=phase_end)
    buy_hold = evaluate_buy_and_hold_by_inst(market)
    primary_baselines, candidates, rows = {}, [], []
    for rule in RETURN_FEATURES:
        for barrier_id, barrier in BARRIERS.items():
            by_inst = run.predictions[(rule, barrier_id)]
            baseline_id = f"{rule}/{barrier_id}"
            primary_trades = {
                inst: execute(by_inst[inst], inputs.hours[inst], market, barrier, delta=None)
                for inst in INSTRUMENTS
            }
            primary = {inst: summarize(trades, market, inst) for inst, trades in primary_trades.items()}
            primary_baselines[baseline_id] = {
                inst: _trade_details(trades, primary[inst]) for inst, trades in primary_trades.items()
            }
            for delta in DELTAS:
                scores, checks, swaps = {}, {}, {}
                for inst in INSTRUMENTS:
                    trades = execute(by_inst[inst], inputs.hours[inst], market, barrier, delta=delta)
                    scores[inst] = score = summarize(trades, market, inst)
                    coin = evaluate_coin_flip(trades, inst_id=inst, model_pf=score.profit_factor)
                    checks[inst] = gate_checks(
                        score, primary[inst], buy_hold_net=buy_hold[inst].total_net_bp,
                        buy_hold_dd=buy_hold[inst].max_drawdown_bp, beaten_seeds=coin.beaten_seeds,
                    )
                    swaps[inst] = {
                        "filtered": _trade_details(trades, score),
                        "primary": {"baseline_id": baseline_id, "trade_count": primary[inst].trade_count},
                        "coin_flip": coin.to_dict(),
                        "gates": checks[inst],
                    }
                candidate = Candidate(Cell(rule, barrier_id, delta), scores, checks)
                candidates.append(candidate)
                rows.append({"cell": candidate.cell.to_dict(), "qualifies": candidate.qualifies, "swaps": swaps})
    chosen, verdict = select_candidate(candidates)
    return {
        "cost_assumptions": dict(COST_ASSUMPTIONS),
        "prediction_manifest": run.manifest,
        "buy_and_hold": {inst: benchmark.to_dict() for inst, benchmark in buy_hold.items()},
        "primary_baselines": primary_baselines,
        "candidates": rows,
        "selected_cell": chosen.cell.to_dict() if chosen is not None else None,
        "eligibility_status": verdict,
    }
