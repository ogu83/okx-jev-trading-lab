"""Point-in-time features over the frozen hourly grid."""

from bisect import bisect_left
from datetime import datetime
from decimal import Decimal
from statistics import pstdev

from .inputs import Funding, HOUR, Hour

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
    hours: list[Hour] | tuple[Hour, ...], funding: list[Funding] | tuple[Funding, ...]
) -> dict[datetime, dict[str, float | None]]:
    by_open = {hour.bar_open_utc: hour for hour in hours}
    events = sorted(funding, key=lambda event: event.settlement_time)
    settlement_times = [event.settlement_time for event in events]
    results = {}
    for hour in hours:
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
