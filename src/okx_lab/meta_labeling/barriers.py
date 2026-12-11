"""Resolve one primary opportunity using the registered hourly barriers."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from fractions import Fraction
from typing import Literal

from okx_lab.signal_dataset.inputs import HOUR, Hour

from .primary import Side

ExitReason = Literal["stop_loss", "take_profit", "time_limit", "time_limit_halt_extended"]


@dataclass(frozen=True)
class Barrier:
    take_profit_multiple: int
    stop_loss_multiple: int
    max_hold: timedelta


BARRIERS = {
    "symmetric_8h": Barrier(2, 2, 8 * HOUR),
    "symmetric_24h": Barrier(2, 2, 24 * HOUR),
}


@dataclass(frozen=True)
class BarrierLabel:
    exit_reason: ExitReason
    exit_price: Fraction
    label_end_utc: datetime

    @property
    def label(self) -> int:
        return int(self.exit_reason == "take_profit")


def resolve_label(
    *,
    entry: Hour,
    side: Side,
    volatility: float | None,
    barrier: Barrier,
    hours: Mapping[datetime, Hour],
    phase_end_utc: datetime,
) -> BarrierLabel | None:
    """Return the hypothetical exit for both labeling and execution."""
    if entry.masked or entry.ohlc is None or volatility is None or not 0 < volatility < 0.5:
        return None
    if side not in (-1, 1):
        raise ValueError("Primary side must be long (+1) or short (-1)")
    entry_close = entry.ohlc[3]
    if not entry_close.is_finite() or entry_close <= 0:
        return None

    bar_open = entry.decision_utc
    deadline = bar_open + barrier.max_hold
    if deadline > phase_end_utc:
        return None

    price = Fraction(entry_close)
    sigma = Fraction(volatility)
    take_profit = price * (1 + side * barrier.take_profit_multiple * sigma)
    stop_loss = price * (1 - side * barrier.stop_loss_multiple * sigma)

    bar_end = bar_open + HOUR
    while bar_end <= phase_end_utc:
        hour = hours.get(bar_open)
        if hour is None:
            raise ValueError(f"Missing unmasked bar at {bar_open.isoformat()}")
        if hour.inst_id != entry.inst_id or hour.bar_open_utc != bar_open:
            raise ValueError(f"Bar identity mismatch at {bar_open.isoformat()}")
        if not hour.masked:
            if hour.ohlc is None:
                raise ValueError(f"Missing unmasked bar at {bar_open.isoformat()}")
            opening, high, low, close = hour.ohlc
            if bar_end > deadline:
                return BarrierLabel("time_limit_halt_extended", Fraction(close), bar_end)

            stop_touched = low <= stop_loss if side == 1 else high >= stop_loss
            if stop_touched:
                gap_price = Fraction(opening)
                fill = min(stop_loss, gap_price) if side == 1 else max(stop_loss, gap_price)
                return BarrierLabel("stop_loss", fill, bar_end)
            profit_touched = high >= take_profit if side == 1 else low <= take_profit
            if profit_touched:
                return BarrierLabel("take_profit", take_profit, bar_end)
            if bar_end == deadline:
                return BarrierLabel("time_limit", Fraction(close), bar_end)

        bar_open = bar_end
        bar_end += HOUR

    raise ValueError("Barrier exit cannot be resolved by the phase wall")
