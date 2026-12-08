"""Point-in-time features over the frozen hourly grid."""

from bisect import bisect_left
from datetime import datetime
from decimal import Decimal
from statistics import pstdev

from .inputs import INSTRUMENTS, Funding, HOUR, Hour, Inputs

APPROVED_SCHEMA_VERSIONS = (1, 2)
RETURN_LAGS = (1, 4, 24)
SAME_SWAP_FEATURES = (
    *(f"return_{lag}h" for lag in RETURN_LAGS),
    "range_fraction_1h", "realized_volatility_24h", "volume_ratio_24h",
    "range_ratio_24h", "last_realized_funding_rate",
)
PEER_RETURNS = ("return_1h", "return_24h")
FEATURE_ALLOWLIST = (
    *SAME_SWAP_FEATURES, *(f"other_swap_{name}" for name in PEER_RETURNS),
    "hour_of_day_utc", "day_of_week_utc",
)

SAME_SWAP_V2_EXTRA_FEATURES = (
    "funding_rate_mean_3",
    "funding_rate_mean_21",
    "funding_rate_change_1",
    "funding_rate_zscore_21",
    "return_72h",
    "return_168h",
    "close_position_168h",
    "realized_volatility_168h",
    "volatility_ratio_24h_168h",
)
V2_NEW_FEATURES = (
    *SAME_SWAP_V2_EXTRA_FEATURES,
    "other_swap_return_4h",
    "return_spread_24h",
)
FEATURE_ALLOWLIST_V2 = (*FEATURE_ALLOWLIST, *V2_NEW_FEATURES)


def feature_allowlist_for_version(schema_version: int) -> tuple[str, ...]:
    if type(schema_version) is not int or schema_version not in APPROVED_SCHEMA_VERSIONS:
        raise ValueError(f"Approved Stage 1 dataset schema versions are {APPROVED_SCHEMA_VERSIONS}")
    return FEATURE_ALLOWLIST if schema_version == 1 else FEATURE_ALLOWLIST_V2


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
    *, decision_utc: datetime | None = None, schema_version: int = 1,
) -> dict[datetime, dict[str, float | None]]:
    feature_allowlist_for_version(schema_version)
    by_open = {hour.bar_open_utc: hour for hour in hours}
    events = sorted(funding, key=lambda event: event.settlement_time)
    settlement_times = [event.settlement_time for event in events]
    same_swap_names = (
        SAME_SWAP_FEATURES
        if schema_version == 1
        else (*SAME_SWAP_FEATURES, *SAME_SWAP_V2_EXTRA_FEATURES)
    )
    max_lag = 24 if schema_version == 1 else 168

    one_hour_ret: dict[datetime, Decimal] = {}
    bar_range_frac: dict[datetime, Decimal] = {}
    for bar in hours:
        if not bar.available:
            continue
        bar_range_frac[bar.bar_open_utc] = fraction(bar)
        prev = by_open.get(bar.bar_open_utc - HOUR)
        if prev is not None and prev.available:
            one_hour_ret[bar.bar_open_utc] = bar.ohlc[3] / prev.ohlc[3] - 1

    funding_cache: dict[int, dict[str, float | None]] = {}
    results = {}
    selected = hours if decision_utc is None else (by_open[decision_utc - HOUR],)
    for hour in selected:
        decision = hour.decision_utc
        values = dict.fromkeys(same_swap_names)
        results[decision] = values
        if not hour.available:
            continue
        window = [hour]
        for lag in range(1, max_lag + 1):
            earlier = by_open.get(hour.bar_open_utc - lag * HOUR)
            if earlier is None or not earlier.available:
                break
            window.append(earlier)
        for lag in RETURN_LAGS:
            if len(window) > lag:
                values[f"return_{lag}h"] = float(hour.ohlc[3] / window[lag].ohlc[3] - 1)
        values["range_fraction_1h"] = float(bar_range_frac[hour.bar_open_utc])
        if len(window) >= 25:
            oldest_25 = window[:25][::-1]
            values["realized_volatility_24h"] = float(pstdev(
                one_hour_ret[bar.bar_open_utc] for bar in oldest_25[1:]
            ))
            values["volume_ratio_24h"] = trailing_ratio([bar.volume_usdt for bar in oldest_25])
            values["range_ratio_24h"] = trailing_ratio([bar_range_frac[bar.bar_open_utc] for bar in oldest_25])

        if schema_version == 2:
            if len(window) > 72:
                values["return_72h"] = float(hour.ohlc[3] / window[72].ohlc[3] - 1)
            if len(window) >= 168:
                bars_168 = window[:168]
                max_high = max(bar.ohlc[1] for bar in bars_168)
                min_low = min(bar.ohlc[2] for bar in bars_168)
                span = max_high - min_low
                values["close_position_168h"] = (
                    float((hour.ohlc[3] - min_low) / span) if span > 0 else None
                )
            if len(window) >= 169:
                values["return_168h"] = float(hour.ohlc[3] / window[168].ohlc[3] - 1)
                rets_168 = [one_hour_ret[window[k].bar_open_utc] for k in range(167, -1, -1)]
                vol_168 = float(pstdev(rets_168))
                values["realized_volatility_168h"] = vol_168
                vol_24 = values["realized_volatility_24h"]
                values["volatility_ratio_24h_168h"] = (
                    (vol_24 / vol_168) if (vol_24 is not None and vol_168 > 0.0) else None
                )

        index = bisect_left(settlement_times, decision) - 1
        if index >= 0:
            values["last_realized_funding_rate"] = float(events[index].realized_rate)
            if schema_version == 2:
                cached = funding_cache.get(index)
                if cached is None:
                    r_last = events[index].realized_rate
                    change_1 = (
                        float(r_last - events[index - 1].realized_rate) if index >= 1 else None
                    )
                    mean_3 = (
                        float(
                            sum(
                                (events[k].realized_rate for k in range(index - 2, index + 1)),
                                Decimal(0),
                            )
                            / Decimal(3)
                        )
                        if index >= 2
                        else None
                    )
                    if index >= 20:
                        w21 = [events[k].realized_rate for k in range(index - 20, index + 1)]
                        mu_21 = sum(w21, Decimal(0)) / Decimal(21)
                        mean_21 = float(mu_21)
                        sigma_21 = pstdev(w21)
                        zscore_21 = float((r_last - mu_21) / sigma_21) if sigma_21 > 0 else None
                    else:
                        mean_21 = None
                        zscore_21 = None
                    cached = {
                        "funding_rate_mean_3": mean_3,
                        "funding_rate_mean_21": mean_21,
                        "funding_rate_change_1": change_1,
                        "funding_rate_zscore_21": zscore_21,
                    }
                    funding_cache[index] = cached
                values.update(cached)
    return results


def build_features(
    inputs: Inputs, *, decision_utc: datetime | None = None, schema_version: int = 1,
) -> dict[str, dict[datetime, dict[str, float | int | None]]]:
    allowlist = feature_allowlist_for_version(schema_version)
    own_features = {
        inst: same_swap_features(
            inputs.hours[inst],
            inputs.funding[inst],
            decision_utc=decision_utc,
            schema_version=schema_version,
        )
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
            values = dict.fromkeys(allowlist)
            rows[decision] = values
            if hour.available:
                values.update(own_features[inst][decision])
                peer_row = own_features[peer].get(decision, {})
                values.update({f"other_swap_{name}": peer_row.get(name) for name in PEER_RETURNS})
                values["hour_of_day_utc"] = decision.hour
                values["day_of_week_utc"] = decision.weekday()
                if schema_version == 2:
                    values["other_swap_return_4h"] = peer_row.get("return_4h")
                    own_r24 = values["return_24h"]
                    peer_r24 = values["other_swap_return_24h"]
                    values["return_spread_24h"] = (
                        (own_r24 - peer_r24)
                        if (own_r24 is not None and peer_r24 is not None)
                        else None
                    )
    return result
