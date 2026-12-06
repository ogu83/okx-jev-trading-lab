"""Forward labels under the approved Stage 1 research cost assumptions."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from fractions import Fraction
from typing import Literal

from .inputs import HOUR, Hour

Label = Literal["long", "short", "no_trade"]
Status = Literal["valid", "masked", "missing_input", "window_end"]


@dataclass(frozen=True)
class LabelCosts:
    version: int = 1
    taker_fee_bp_per_fill: int = 5
    adverse_slippage_bp_per_fill: int = 2

    @property
    def round_trip_cost_bp(self) -> int:
        return 2 * (self.taker_fee_bp_per_fill + self.adverse_slippage_bp_per_fill)


LABEL_COSTS = LabelCosts()
BAND = Fraction(LABEL_COSTS.round_trip_cost_bp, 10_000)


@dataclass(frozen=True)
class Target:
    label_end_utc: datetime
    status: Status
    label: Label | None = None
    forward_return: Decimal | None = None


def classify_return(entry_close: Decimal, exit_close: Decimal) -> Label:
    if not (entry_close.is_finite() and exit_close.is_finite() and entry_close > 0 and exit_close > 0):
        raise ValueError("Label reference prices must be finite and positive")
    # Fraction preserves exact comparisons even under a low Decimal precision context.
    entry = Fraction(entry_close)
    exit_price = Fraction(exit_close)
    if exit_price > entry * (1 + BAND):
        return "long"
    if exit_price < entry * (1 - BAND):
        return "short"
    return "no_trade"


def build_labels(
    hours: Sequence[Hour], horizon_hours: int, window_end_utc: datetime
) -> dict[datetime, Target]:
    if type(horizon_hours) is not int or horizon_hours < 1:
        raise ValueError("Label horizon must be a positive whole number of hours")
    by_open = {bar.bar_open_utc: bar for bar in hours}
    targets = {}
    for bar in hours:
        label_end = bar.decision_utc + horizon_hours * HOUR
        in_window_steps = min(horizon_hours, (window_end_utc - bar.decision_utc) // HOUR)
        path = [by_open.get(bar.bar_open_utc + offset * HOUR) for offset in range(in_window_steps + 1)]
        if any(item is not None and item.masked for item in path):
            target = Target(label_end, "masked")
        elif any(item is None or not item.available for item in path):
            target = Target(label_end, "missing_input")
        elif label_end > window_end_utc:
            target = Target(label_end, "window_end")
        else:
            entry_close = bar.ohlc[3]
            exit_close = path[-1].ohlc[3]
            label = classify_return(entry_close, exit_close)
            target = Target(label_end, "valid", label, (exit_close - entry_close) / entry_close)
        targets[bar.bar_open_utc] = target
    return targets
