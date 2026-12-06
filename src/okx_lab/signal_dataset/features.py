"""Point-in-time features over the frozen hourly grid."""

from bisect import bisect_left
from datetime import datetime
from decimal import Decimal
from statistics import pstdev

from .inputs import INSTRUMENTS, Funding, HOUR, Hour, Inputs

RETURN_LAGS = (1, 4, 24)
SAME_SWAP_FEATURES = (
    *(f"return_{lag}h" for lag in RETURN_LAGS),
    "range_fraction_1h", "realized_volatility_24h", "volume_ratio_24h",
    "range_ratio_24h", "last_realized_funding_rate",
)


def fraction(hour: Hour) -> Decimal:
    _, high, low, close = hour.ohlc
    return (high - low) / close


def trailing_ratio(values: list[Decimal | None]) -> float | None:
    if any(value is None for value in values):
        return None
    total = sum(values[:-1])
    return float(values[-1] * 24 / total) if total > 0 else None


def same_swap_features(
    hours: list[Hour] | tuple[Hour, ...], funding: list[Funding] | tuple[Funding, ...],
    *, decision_utc: datetime | None = None,
) -> dict[datetime, dict[str, float | None]]:
    by_open = {hour.bar_open_utc: hour for hour in hours}
    events = sorted(funding, key=lambda event: event.settlement_time)
    settlement_times = [event.settlement_time for event in events]
    results = {}
    selected = hours if decision_utc is None else (by_open[decision_utc - HOUR],)
    for hour in selected:
        decision = hour.decision_utc
        values = dict.fromkeys(SAME_SWAP_FEATURES)
        results[decision] = values
        if not hour.available:
            continue
        window = [hour]
        for lag in range(1, 25):
            earlier = by_open.get(hour.bar_open_utc - lag * HOUR)
            if earlier is None or not earlier.available:
                break
            window.append(earlier)
        for lag in RETURN_LAGS:
            if len(window) > lag:
                values[f"return_{lag}h"] = float(hour.ohlc[3] / window[lag].ohlc[3] - 1)
        values["range_fraction_1h"] = float(fraction(hour))
        if len(window) == 25:
            oldest_first = window[::-1]
            closes = [bar.ohlc[3] for bar in oldest_first]
            values["realized_volatility_24h"] = float(pstdev(
                newer / older - 1 for older, newer in zip(closes, closes[1:])
            ))
            values["volume_ratio_24h"] = trailing_ratio([bar.volume_usdt for bar in oldest_first])
            values["range_ratio_24h"] = trailing_ratio([fraction(bar) for bar in oldest_first])
        index = bisect_left(settlement_times, decision) - 1
        if index >= 0:
            values["last_realized_funding_rate"] = float(events[index].realized_rate)
    return results


PEER_RETURNS = ("return_1h", "return_24h")
FEATURE_ALLOWLIST = (
    *SAME_SWAP_FEATURES, *(f"other_swap_{name}" for name in PEER_RETURNS),
    "hour_of_day_utc", "day_of_week_utc",
)


def build_features(
    inputs: Inputs, *, decision_utc: datetime | None = None,
) -> dict[str, dict[datetime, dict[str, float | int | None]]]:
    own_features = {
        inst: same_swap_features(inputs.hours[inst], inputs.funding[inst], decision_utc=decision_utc)
        for inst in INSTRUMENTS
    }
    result = {}
    for inst, peer in (INSTRUMENTS, INSTRUMENTS[::-1]):
        rows = {}
        result[inst] = rows
        for hour in inputs.hours[inst]:
            decision = hour.decision_utc
            if decision not in own_features[inst]:
                continue
            values = dict.fromkeys(FEATURE_ALLOWLIST)
            rows[decision] = values
            if hour.available:
                values.update(own_features[inst][decision])
                peer_row = own_features[peer].get(decision, {})
                values.update({f"other_swap_{name}": peer_row.get(name) for name in PEER_RETURNS})
                values["hour_of_day_utc"] = decision.hour
                values["day_of_week_utc"] = decision.weekday()
    return result
