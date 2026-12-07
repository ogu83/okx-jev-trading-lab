"""Non-overlapping development PnL engine with structural holdout isolation and exact Decimal/Fraction math."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from fractions import Fraction

from okx_lab.direction_model.decisions import decide
from okx_lab.direction_model.splits import DEV_START, HOLDOUT_START
from okx_lab.signal_dataset.dataset import APPROVED_HORIZONS
from okx_lab.signal_dataset.inputs import HOUR, INSTRUMENTS

DEV_PHASE_START = DEV_START
DEV_PHASE_END = HOLDOUT_START

TAKER_FEE_BP_PER_FILL = 5
ADVERSE_SLIPPAGE_BP_PER_FILL = 2
FILL_COST_BP = Fraction(TAKER_FEE_BP_PER_FILL + ADVERSE_SLIPPAGE_BP_PER_FILL)
ROUND_TRIP_COST_BP = 2 * FILL_COST_BP
BP_SCALE = Fraction(10_000)


def _require_utc_hour(stamp: datetime, label: str) -> None:
    if (
        not isinstance(stamp, datetime)
        or stamp.tzinfo is None
        or stamp.utcoffset() != HOUR * 0
        or stamp.minute
        or stamp.second
        or stamp.microsecond
    ):
        raise ValueError(f"Expected an exact UTC hour timestamp for {label}: {stamp!r}")


def _require_utc(stamp: datetime, label: str) -> None:
    if not isinstance(stamp, datetime) or stamp.tzinfo is None or stamp.utcoffset() != HOUR * 0:
        raise ValueError(f"Expected a timezone-aware UTC timestamp for {label}: {stamp!r}")


@dataclass(frozen=True)
class CandleBar:
    inst_id: str
    open_time: datetime
    close_time: datetime
    close: Decimal
    is_masked: bool = False

    def __post_init__(self) -> None:
        if self.inst_id not in INSTRUMENTS:
            raise ValueError(f"Unsupported instrument: {self.inst_id!r}")
        _require_utc_hour(self.open_time, "open_time")
        _require_utc_hour(self.close_time, "close_time")
        if self.close_time != self.open_time + HOUR:
            raise ValueError(f"Expected 1H bar alignment at {self.open_time.isoformat()}")
        if not isinstance(self.close, Decimal):
            raise TypeError("Candle close price must be a Decimal, not float")
        if not self.close.is_finite() or self.close <= 0:
            raise ValueError(f"Candle close must be finite and positive at {self.open_time.isoformat()}")


@dataclass(frozen=True)
class FundingEvent:
    inst_id: str
    settlement_time: datetime
    realized_rate: Decimal

    def __post_init__(self) -> None:
        if self.inst_id not in INSTRUMENTS:
            raise ValueError(f"Unsupported instrument: {self.inst_id!r}")
        _require_utc(self.settlement_time, "settlement_time")
        if not isinstance(self.realized_rate, Decimal):
            raise TypeError("Funding realized_rate must be a Decimal, not float")
        if not self.realized_rate.is_finite():
            raise ValueError(f"Non-finite realized_rate at {self.settlement_time.isoformat()}")


@dataclass(frozen=True)
class DecisionRow:
    """Prediction inputs for PnL evaluation; deliberately excludes label and forward_return."""

    inst_id: str
    bar_open_utc: datetime
    decision_utc: datetime
    fold_start_utc: datetime
    p_short: float
    p_no_trade: float
    p_long: float
    available: bool
    phase: str = "development"

    def __post_init__(self) -> None:
        if self.inst_id not in INSTRUMENTS:
            raise ValueError(f"Unsupported instrument: {self.inst_id!r}")
        _require_utc_hour(self.bar_open_utc, "bar_open_utc")
        _require_utc_hour(self.decision_utc, "decision_utc")
        _require_utc_hour(self.fold_start_utc, "fold_start_utc")
        if self.decision_utc != self.bar_open_utc + HOUR:
            raise ValueError(f"Decision timestamp mismatch at {self.decision_utc.isoformat()}")


@dataclass(frozen=True)
class ExecutedTrade:
    inst_id: str
    direction: str
    fold_start_utc: datetime
    entry_utc: datetime
    scheduled_exit_utc: datetime
    actual_exit_utc: datetime
    entry_price: Decimal
    exit_price: Decimal
    gross_price_bp: Fraction
    fee_slippage_bp: Fraction
    funding_bp: Fraction
    net_bp: Fraction
    halt_extended: bool
    extension_hours: int
    settlement_count: int
    funding_settlements: tuple[FundingEvent, ...]


@dataclass(frozen=True)
class SwapSimulationResult:
    inst_id: str
    horizon_hours: int
    tau: float
    trades: tuple[ExecutedTrade, ...]
    decision_rows: int
    ignored_in_position: int
    halt_blocked_entries: int
    halt_extended_exits: int
    horizon_exceeds_phase_end: int


class PhaseMarketData:
    """Immutable market slice bounded strictly by the development/holdout wall."""

    def __init__(
        self,
        *,
        phase_start_utc: datetime,
        phase_end_utc: datetime,
        wall_utc: datetime,
        bars_by_close: Mapping[str, Mapping[datetime, CandleBar]],
        funding_by_inst: Mapping[str, tuple[FundingEvent, ...]],
    ) -> None:
        self.phase_start_utc = phase_start_utc
        self.phase_end_utc = phase_end_utc
        self.wall_utc = wall_utc
        self._bars_by_close = {inst: dict(mapping) for inst, mapping in bars_by_close.items()}
        self._funding_by_inst = {inst: tuple(events) for inst, events in funding_by_inst.items()}
        self._settlement_times = {
            inst: tuple(ev.settlement_time for ev in events)
            for inst, events in self._funding_by_inst.items()
        }

    def _check_wall(self, timestamp: datetime) -> None:
        if timestamp > self.phase_end_utc or timestamp > self.wall_utc:
            raise ValueError(
                f"Holdout / phase wall violation: lookup at {timestamp.isoformat()} exceeds {self.phase_end_utc.isoformat()}"
            )

    def candles_for(self, inst_id: str) -> tuple[CandleBar, ...]:
        return tuple(
            sorted(self._bars_by_close.get(inst_id, {}).values(), key=lambda b: b.open_time)
        )

    def funding_for(self, inst_id: str) -> tuple[FundingEvent, ...]:
        return self._funding_by_inst.get(inst_id, ())

    def reference_bar(self, inst_id: str, timestamp: datetime) -> CandleBar | None:
        _require_utc_hour(timestamp, "reference_timestamp")
        self._check_wall(timestamp)
        return self._bars_by_close.get(inst_id, {}).get(timestamp)

    def reference_price(self, inst_id: str, timestamp: datetime) -> Decimal:
        bar = self.reference_bar(inst_id, timestamp)
        if bar is None or bar.is_masked:
            raise ValueError(f"Unavailable or masked reference price for {inst_id} at {timestamp.isoformat()}")
        return bar.close

    def funding_in_interval(
        self, inst_id: str, start_exclusive: datetime, end_inclusive: datetime
    ) -> tuple[FundingEvent, ...]:
        _require_utc(start_exclusive, "start_exclusive")
        _require_utc(end_inclusive, "end_inclusive")
        self._check_wall(end_inclusive)
        if end_inclusive <= start_exclusive:
            return ()
        times = self._settlement_times.get(inst_id, ())
        events = self._funding_by_inst.get(inst_id, ())
        left = bisect_right(times, start_exclusive)
        right = bisect_right(times, end_inclusive)
        return events[left:right]


def build_development_market_data(
    candles: Iterable[CandleBar],
    funding: Iterable[FundingEvent],
    *,
    phase_start_utc: datetime = DEV_PHASE_START,
    phase_end_utc: datetime = DEV_PHASE_END,
) -> PhaseMarketData:
    """Structurally slice out all post-wall holdout candles and funding before engine construction."""
    _require_utc_hour(phase_start_utc, "phase_start_utc")
    _require_utc_hour(phase_end_utc, "phase_end_utc")
    if phase_start_utc >= phase_end_utc:
        raise ValueError("phase_start_utc must precede phase_end_utc")
    if phase_end_utc > DEV_PHASE_END:
        raise ValueError(
            f"Development market slice cannot extend past holdout wall {DEV_PHASE_END.isoformat()}"
        )

    earliest_open = phase_start_utc - HOUR
    bars_by_close: dict[str, dict[datetime, CandleBar]] = {inst: {} for inst in INSTRUMENTS}
    for bar in candles:
        # Structural holdout wall: drop every candle opening at or after phase_end_utc (close_time > phase_end_utc).
        if not (earliest_open <= bar.open_time < phase_end_utc):
            continue
        inst_bars = bars_by_close[bar.inst_id]
        if bar.close_time in inst_bars:
            raise ValueError(f"Duplicate candle for {bar.inst_id} closing at {bar.close_time.isoformat()}")
        inst_bars[bar.close_time] = bar

    raw_funding: dict[str, list[FundingEvent]] = {inst: [] for inst in INSTRUMENTS}
    for event in funding:
        # Structural holdout wall: keep only settlements in (phase_start_utc - 1h, phase_end_utc].
        # Any settlement strictly after phase_end_utc belongs to holdout and is stripped here.
        if phase_start_utc - HOUR < event.settlement_time <= phase_end_utc:
            raw_funding[event.inst_id].append(event)

    funding_by_inst: dict[str, tuple[FundingEvent, ...]] = {}
    for inst, items in raw_funding.items():
        ordered = sorted(items, key=lambda ev: ev.settlement_time)
        seen_times: set[datetime] = set()
        for ev in ordered:
            if ev.settlement_time in seen_times:
                raise ValueError(f"Duplicate funding settlement for {inst} at {ev.settlement_time.isoformat()}")
            seen_times.add(ev.settlement_time)
        funding_by_inst[inst] = tuple(ordered)

    return PhaseMarketData(
        phase_start_utc=phase_start_utc,
        phase_end_utc=phase_end_utc,
        wall_utc=DEV_PHASE_END,
        bars_by_close=bars_by_close,
        funding_by_inst=funding_by_inst,
    )


def build_executed_trade(
    *,
    inst_id: str,
    direction: str,
    fold_start_utc: datetime,
    entry_utc: datetime,
    scheduled_exit_utc: datetime,
    actual_exit_utc: datetime,
    entry_price: Decimal,
    exit_price: Decimal,
    market: PhaseMarketData,
) -> ExecutedTrade:
    if direction not in ("long", "short"):
        raise ValueError(f"Invalid trade direction: {direction!r}")
    sign = 1 if direction == "long" else -1
    p_entry = Fraction(entry_price)
    p_exit = Fraction(exit_price)
    gross_price_bp = BP_SCALE * sign * (p_exit - p_entry) / p_entry
    settlements = market.funding_in_interval(inst_id, entry_utc, actual_exit_utc)
    funding_bp = -BP_SCALE * sign * sum((Fraction(ev.realized_rate) for ev in settlements), Fraction(0))
    net_bp = gross_price_bp - ROUND_TRIP_COST_BP + funding_bp
    halt_extended = actual_exit_utc > scheduled_exit_utc
    extension_hours = (actual_exit_utc - scheduled_exit_utc) // HOUR
    return ExecutedTrade(
        inst_id=inst_id,
        direction=direction,
        fold_start_utc=fold_start_utc,
        entry_utc=entry_utc,
        scheduled_exit_utc=scheduled_exit_utc,
        actual_exit_utc=actual_exit_utc,
        entry_price=entry_price,
        exit_price=exit_price,
        gross_price_bp=gross_price_bp,
        fee_slippage_bp=ROUND_TRIP_COST_BP,
        funding_bp=funding_bp,
        net_bp=net_bp,
        halt_extended=halt_extended,
        extension_hours=extension_hours,
        settlement_count=len(settlements),
        funding_settlements=settlements,
    )


def simulate_swap(
    decisions: Sequence[DecisionRow],
    market: PhaseMarketData,
    *,
    inst_id: str,
    horizon_hours: int,
    tau: float,
) -> SwapSimulationResult:
    if inst_id not in INSTRUMENTS:
        raise ValueError(f"Unsupported instrument: {inst_id!r}")
    if type(horizon_hours) is not int or horizon_hours not in APPROVED_HORIZONS:
        raise ValueError(f"Approved Stage 1 horizons are {APPROVED_HORIZONS}")

    for row in decisions:
        if row.phase != "development":
            raise ValueError("Strategy development PnL engine refuses non-development rows")
        if row.inst_id != inst_id:
            raise ValueError(f"Expected {inst_id} rows only, got {row.inst_id}")
        if row.decision_utc >= DEV_PHASE_END or row.decision_utc >= market.phase_end_utc:
            raise ValueError(
                f"Decision at {row.decision_utc.isoformat()} crosses development phase end {market.phase_end_utc.isoformat()}"
            )
        if row.decision_utc < market.phase_start_utc:
            raise ValueError(
                f"Decision at {row.decision_utc.isoformat()} precedes phase start {market.phase_start_utc.isoformat()}"
            )

    ordered = sorted(decisions, key=lambda r: r.decision_utc)
    for prev, curr in zip(ordered, ordered[1:]):
        if prev.decision_utc == curr.decision_utc:
            raise ValueError(f"Duplicate decision timestamp for {inst_id}: {curr.decision_utc.isoformat()}")

    trades: list[ExecutedTrade] = []
    open_exit_utc: datetime | None = None
    ignored_in_position = 0
    halt_blocked_entries = 0
    halt_extended_exits = 0
    horizon_exceeds_phase_end = 0

    for row in ordered:
        t_entry = row.decision_utc
        probs = (row.p_short, row.p_no_trade, row.p_long)
        ref_bar = market.reference_bar(inst_id, t_entry)
        # Point-in-time entry availability only: checks [t_entry - 1h, t_entry), never [t_entry, t_entry + 1h).
        bar_unmasked = ref_bar is not None and not ref_bar.is_masked
        effective_available = row.available and bar_unmasked

        if open_exit_utc is not None and t_entry < open_exit_utc:
            in_pos_call, _ = decide(probs, effective_available, tau)
            if in_pos_call != "abstain":
                ignored_in_position += 1
            continue

        raw_call, _ = decide(probs, True, tau)
        direction, _ = decide(probs, effective_available, tau)
        if direction == "abstain":
            if raw_call != "abstain" and not effective_available:
                halt_blocked_entries += 1
            continue

        t_sched_exit = t_entry + horizon_hours * HOUR
        if t_sched_exit > market.phase_end_utc:
            horizon_exceeds_phase_end += 1
            continue

        t_candidate = t_sched_exit
        while True:
            if t_candidate > market.phase_end_utc:
                raise ValueError(
                    f"Halt extends past phase end {market.phase_end_utc.isoformat()} for trade at {t_entry.isoformat()}"
                )
            exit_bar = market.reference_bar(inst_id, t_candidate)
            if exit_bar is None:
                raise ValueError(f"Missing exit candle for {inst_id} closing at {t_candidate.isoformat()}")
            if not exit_bar.is_masked:
                t_actual_exit = t_candidate
                exit_price = exit_bar.close
                break
            t_candidate += HOUR

        assert ref_bar is not None
        trade = build_executed_trade(
            inst_id=inst_id,
            direction=direction,
            fold_start_utc=row.fold_start_utc,
            entry_utc=t_entry,
            scheduled_exit_utc=t_sched_exit,
            actual_exit_utc=t_actual_exit,
            entry_price=ref_bar.close,
            exit_price=exit_price,
            market=market,
        )
        if trade.halt_extended:
            halt_extended_exits += 1
        trades.append(trade)
        open_exit_utc = t_actual_exit

    return SwapSimulationResult(
        inst_id=inst_id,
        horizon_hours=horizon_hours,
        tau=tau,
        trades=tuple(trades),
        decision_rows=len(ordered),
        ignored_in_position=ignored_in_position,
        halt_blocked_entries=halt_blocked_entries,
        halt_extended_exits=halt_extended_exits,
        horizon_exceeds_phase_end=horizon_exceeds_phase_end,
    )


def simulate_candidate(
    decisions_by_inst: Mapping[str, Sequence[DecisionRow]],
    market: PhaseMarketData,
    *,
    horizon_hours: int,
    tau: float,
) -> dict[str, SwapSimulationResult]:
    return {
        inst: simulate_swap(
            decisions_by_inst[inst], market, inst_id=inst, horizon_hours=horizon_hours, tau=tau
        )
        for inst in INSTRUMENTS
    }
