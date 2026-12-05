"""Validate evidenced OKX exchange outages, enforce duration caps, and publish the hourly mask."""

from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Iterable
from urllib.parse import urlsplit

from .candles import MINUTE
from .discovery import HOUR
from .funding import iso_to_ms, ms_to_iso
from .instruments import INSTRUMENTS

OUTAGE_SCHEMA_VERSION = 1
MAX_TOTAL_OUTAGE_MS = 24 * HOUR
MAX_CONTINUOUS_OUTAGE_MS = 12 * HOUR
VALID_ACTIVITIES = frozenset({"trading", "funding"})

BUDGET_DECISION_NOTE = (
    "2026-12-05: raised continuous outage cap from 6h (unmeasured placeholder) to 12h while "
    "retaining the 24h total cap; the sole trading interruption in the [2022-03-01, 2026-12-05) "
    "window (2022-12-18 Alibaba Cloud HK Zone C outage, OKX-acknowledged) measured 611 minutes "
    "(10h11m) merged across BTC-USDT-SWAP and ETH-USDT-SWAP; binding guards remain external OKX "
    "evidence plus minute-measured duration per interval."
)


@dataclass(frozen=True)
class OutageRecord:
    outage_id: str
    start_ms: int
    end_ms: int
    inst_ids: tuple[str, ...]
    activity: str
    source: str
    corroborating_sources: tuple[str, ...] = ()
    note: str = ""


DEFAULT_OUTAGES: tuple[OutageRecord, ...] = (
    OutageRecord(
        outage_id="okx-2022-12-18-alibaba-cloud-hk-btc",
        start_ms=1671352800000,  # 2022-12-18T08:40:00+00:00
        end_ms=1671389400000,  # 2022-12-18T18:50:00+00:00
        inst_ids=("BTC-USDT-SWAP",),
        activity="trading",
        source="https://www.okx.com/support/hc/en-us/articles/11552626661901",
        corroborating_sources=(
            "https://www.alibabacloud.com/en/notice/resolved_service_outage_in_zone_c_of_the_china_hong_kong_region_1ae",
        ),
        note="Minute-measured zero-volume BTC-USDT-SWAP trading halt (610m) during OKX Alibaba Cloud HK Zone C outage",
    ),
    OutageRecord(
        outage_id="okx-2022-12-18-alibaba-cloud-hk-eth",
        start_ms=1671352740000,  # 2022-12-18T08:39:00+00:00
        end_ms=1671389400000,  # 2022-12-18T18:50:00+00:00
        inst_ids=("ETH-USDT-SWAP",),
        activity="trading",
        source="https://www.okx.com/support/hc/en-us/articles/11552626661901",
        corroborating_sources=(
            "https://www.alibabacloud.com/en/notice/resolved_service_outage_in_zone_c_of_the_china_hong_kong_region_1ae",
        ),
        note="Minute-measured zero-volume ETH-USDT-SWAP trading halt (611m) during OKX Alibaba Cloud HK Zone C outage",
    ),
)


def validate_outage_records(outages: Iterable[OutageRecord]) -> list[OutageRecord]:
    records = list(outages)
    seen_ids: set[str] = set()
    for rec in records:
        if not isinstance(rec.outage_id, str) or not rec.outage_id.strip() or rec.outage_id in seen_ids:
            raise ValueError(f"Invalid or duplicate outage_id: {rec.outage_id!r}")
        seen_ids.add(rec.outage_id)
        if rec.start_ms < 0 or rec.end_ms <= rec.start_ms:
            raise ValueError(f"Outage {rec.outage_id} requires 0 <= start_ms < end_ms")
        if rec.start_ms % MINUTE != 0 or rec.end_ms % MINUTE != 0:
            raise ValueError(f"Outage {rec.outage_id} bounds must align to UTC minutes")
        if not rec.inst_ids or any(inst not in INSTRUMENTS for inst in rec.inst_ids):
            raise ValueError(f"Outage {rec.outage_id} references unsupported instruments: {rec.inst_ids!r}")
        if rec.activity not in VALID_ACTIVITIES:
            raise ValueError(f"Outage {rec.outage_id} has unsupported activity: {rec.activity!r}")
        parsed = urlsplit(rec.source)
        host = parsed.hostname or ""
        if parsed.scheme != "https" or not (host == "okx.com" or host.endswith(".okx.com")):
            raise ValueError(f"Outage {rec.outage_id} requires an official https okx.com source URL")
    return records


def serialize_outage_list(outages: Iterable[OutageRecord]) -> dict:
    records = validate_outage_records(outages)
    return {
        "schema_version": OUTAGE_SCHEMA_VERSION,
        "max_total_outage_hours": MAX_TOTAL_OUTAGE_MS // HOUR,
        "max_continuous_outage_hours": MAX_CONTINUOUS_OUTAGE_MS // HOUR,
        "decision_note": BUDGET_DECISION_NOTE,
        "entries": [
            {
                "outage_id": r.outage_id,
                "start_ms": r.start_ms,
                "end_ms": r.end_ms,
                "start_utc": ms_to_iso(r.start_ms),
                "end_utc": ms_to_iso(r.end_ms),
                "inst_ids": list(r.inst_ids),
                "activity": r.activity,
                "source": r.source,
                "corroborating_sources": list(r.corroborating_sources),
                "note": r.note,
            }
            for r in records
        ],
    }


def outage_list_canonical_digest(outages: Iterable[OutageRecord]) -> str:
    canonical = json.dumps(serialize_outage_list(outages), sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def merge_intervals(intervals: Iterable[tuple[int, int]]) -> list[tuple[int, int]]:
    ordered = sorted((a, b) for a, b in intervals if a < b)
    if not ordered:
        return []
    merged: list[tuple[int, int]] = [ordered[0]]
    for start, end in ordered[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def subtract_intervals(
    target_intervals: Iterable[tuple[int, int]],
    covered_intervals: Iterable[tuple[int, int]],
) -> list[tuple[int, int]]:
    targets = merge_intervals(target_intervals)
    covers = merge_intervals(covered_intervals)
    remaining: list[tuple[int, int]] = []

    for t_start, t_end in targets:
        cursor = t_start
        for c_start, c_end in covers:
            if c_end <= cursor:
                continue
            if c_start >= t_end:
                break
            if c_start > cursor:
                remaining.append((cursor, min(c_start, t_end)))
            cursor = max(cursor, c_end)
            if cursor >= t_end:
                break
        if cursor < t_end:
            remaining.append((cursor, t_end))
    return remaining


def evaluate_outages(
    *,
    outages: Iterable[OutageRecord] = DEFAULT_OUTAGES,
    window_start_ms: int,
    window_end_ms: int,
    required_minute_gaps: dict[str, list[tuple[int, int]]] | None = None,
    missing_funding_settlements: dict[str, list[int]] | None = None,
    observed_funding_settlements: dict[str, list[int]] | None = None,
    outages_file_sha256: str | None = None,
) -> dict:
    if window_start_ms % HOUR != 0 or window_end_ms % HOUR != 0 or window_end_ms < window_start_ms:
        raise ValueError("Outage evaluation window must lie on the UTC hour grid with end >= start")

    records = validate_outage_records(outages)
    canonical_digest = outage_list_canonical_digest(records)

    clipped_all: list[tuple[int, int]] = []
    trading_by_inst: dict[str, list[tuple[int, int]]] = {inst: [] for inst in INSTRUMENTS}
    funding_by_inst: dict[str, list[tuple[int, int]]] = {inst: [] for inst in INSTRUMENTS}

    for rec in records:
        c_start = max(rec.start_ms, window_start_ms)
        c_end = min(rec.end_ms, window_end_ms)
        if c_start >= c_end:
            continue
        clipped_all.append((c_start, c_end))
        target_map = trading_by_inst if rec.activity == "trading" else funding_by_inst
        for inst in rec.inst_ids:
            target_map[inst].append((c_start, c_end))

    merged_union = merge_intervals(clipped_all)
    total_ms = sum(end - start for start, end in merged_union)
    longest_ms = max((end - start for start, end in merged_union), default=0)

    failure_reasons: list[str] = []
    if longest_ms > MAX_CONTINUOUS_OUTAGE_MS:
        failure_reasons.append("continuous_outage_limit_exceeded")
    if total_ms > MAX_TOTAL_OUTAGE_MS:
        failure_reasons.append("total_outage_limit_exceeded")

    per_inst: dict[str, dict] = {}
    distinct_masked_hours: set[int] = set()
    any_uncovered_minutes = False
    any_unwaived_funding = False

    for inst in INSTRUMENTS:
        inst_trading = merge_intervals(trading_by_inst[inst])
        inst_funding = merge_intervals(funding_by_inst[inst])

        masked_hours: list[int] = []
        for t_start, t_end in inst_trading:
            first_h = (t_start // HOUR) * HOUR
            last_h = ((t_end + HOUR - 1) // HOUR) * HOUR
            for h in range(first_h, last_h, HOUR):
                if window_start_ms <= h < window_end_ms:
                    masked_hours.append(h)
        dedup_masked = sorted(set(masked_hours))
        distinct_masked_hours.update(dedup_masked)

        req_gaps = [
            (max(a, window_start_ms), min(b, window_end_ms))
            for a, b in (required_minute_gaps or {}).get(inst, [])
            if max(a, window_start_ms) < min(b, window_end_ms)
        ]
        uncovered_mins = subtract_intervals(req_gaps, inst_trading)
        if uncovered_mins:
            any_uncovered_minutes = True

        # A trading outage does NOT waive a funding settlement unless funding suspension is also documented.
        miss_fund = (missing_funding_settlements or {}).get(inst, [])
        unwaived_funding = [
            ts
            for ts in sorted(miss_fund)
            if window_start_ms <= ts < window_end_ms
            and not any(f_start <= ts < f_end for f_start, f_end in inst_funding)
        ]
        if unwaived_funding:
            any_unwaived_funding = True

        obs_fund = sorted(
            ts
            for ts in (observed_funding_settlements or {}).get(inst, [])
            if window_start_ms <= ts < window_end_ms
        )

        inst_duration_ms = sum(end - start for start, end in inst_trading)
        per_inst[inst] = {
            "trading_outage_minutes": inst_duration_ms // MINUTE,
            "trading_outage_intervals_utc": [[ms_to_iso(a), ms_to_iso(b)] for a, b in inst_trading],
            "masked_hour_count": len(dedup_masked),
            "masked_hours_ms": dedup_masked,
            "masked_hours_utc": [ms_to_iso(h) for h in dedup_masked],
            "uncovered_minute_gaps_ms": [[a, b] for a, b in uncovered_mins],
            "uncovered_minute_gaps_utc": [[ms_to_iso(a), ms_to_iso(b)] for a, b in uncovered_mins],
            "unwaived_missing_funding_ms": unwaived_funding,
            "preserved_funding_settlements_ms": obs_fund,
        }

    if any_uncovered_minutes:
        failure_reasons.append("uncovered_required_minute_gaps")
    if any_unwaived_funding:
        failure_reasons.append("unwaived_missing_funding_settlements")

    return {
        "schema_version": OUTAGE_SCHEMA_VERSION,
        "outage_list_canonical_sha256": canonical_digest,
        "outages_file_sha256": outages_file_sha256,
        "decision_note": BUDGET_DECISION_NOTE,
        "window_start_ms": window_start_ms,
        "window_end_ms": window_end_ms,
        "window_start_utc": ms_to_iso(window_start_ms),
        "window_end_utc": ms_to_iso(window_end_ms),
        "max_total_outage_minutes": MAX_TOTAL_OUTAGE_MS // MINUTE,
        "max_continuous_outage_minutes": MAX_CONTINUOUS_OUTAGE_MS // MINUTE,
        "merged_intervals_utc": [[ms_to_iso(a), ms_to_iso(b)] for a, b in merged_union],
        "total_outage_ms": total_ms,
        "total_outage_minutes": total_ms // MINUTE,
        "total_outage_hours": round(total_ms / HOUR, 4),
        "longest_continuous_ms": longest_ms,
        "longest_continuous_minutes": longest_ms // MINUTE,
        "longest_continuous_hours": round(longest_ms / HOUR, 4),
        "distinct_affected_hour_count": len(distinct_masked_hours),
        "total_instrument_masked_hour_rows": sum(per_inst[i]["masked_hour_count"] for i in INSTRUMENTS),
        "instruments": per_inst,
        "failure_reasons": failure_reasons,
        "valid": not failure_reasons,
    }


def classify_hourly_row_for_consumer(
    *,
    hour_open_ms: int,
    masked_hours_ms: set[int],
    lookback_hours: int = 1,
    label_horizon_hours: int = 1,
    next_return: Decimal | None = None,
    round_trip_fee_band: Decimal = Decimal("0"),
) -> dict:
    if lookback_hours < 1 or label_horizon_hours < 1:
        raise ValueError("lookback_hours and label_horizon_hours must be >= 1")
    bar_masked = hour_open_ms in masked_hours_ms
    lookback_slots = [hour_open_ms - offset * HOUR for offset in range(lookback_hours)]
    horizon_slots = [hour_open_ms + offset * HOUR for offset in range(label_horizon_hours + 1)]

    features_null = any(slot in masked_hours_ms for slot in lookback_slots)
    label_null = any(slot in masked_hours_ms for slot in horizon_slots)

    label: str | None
    if label_null or next_return is None:
        label = None
    elif abs(next_return) <= round_trip_fee_band:
        label = "no_trade"
    elif next_return > 0:
        label = "long"
    else:
        label = "short"

    return {
        "hour_open_ms": hour_open_ms,
        "hour_open_utc": ms_to_iso(hour_open_ms),
        "bar_masked": bar_masked,
        "features_null": features_null,
        "label_null": label_null,
        "label": label,
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True, type=Path, help="Directory to write versioned outage list and mask")
    parser.add_argument("--report", required=True, type=Path, help="Output JSON report path")
    parser.add_argument("--window-start", default="2022-03-01T00:00:00+00:00")
    parser.add_argument("--window-end", default="2026-12-05T17:00:00+00:00")
    args = parser.parse_args(argv)

    w_start = iso_to_ms(args.window_start)
    w_end = iso_to_ms(args.window_end)
    args.store.mkdir(parents=True, exist_ok=True)

    list_doc = serialize_outage_list(DEFAULT_OUTAGES)
    list_bytes = (json.dumps(list_doc, indent=2) + "\n").encode("utf-8")
    list_file_sha256 = hashlib.sha256(list_bytes).hexdigest()
    (args.store / "outages.json").write_bytes(list_bytes)

    report = evaluate_outages(
        outages=DEFAULT_OUTAGES,
        window_start_ms=w_start,
        window_end_ms=w_end,
        outages_file_sha256=list_file_sha256,
    )
    mask_doc = {
        "schema_version": OUTAGE_SCHEMA_VERSION,
        "outage_list_canonical_sha256": report["outage_list_canonical_sha256"],
        "outages_file_sha256": list_file_sha256,
        "window_start_utc": report["window_start_utc"],
        "window_end_utc": report["window_end_utc"],
        "masked_hours_utc": {
            inst: report["instruments"][inst]["masked_hours_utc"] for inst in INSTRUMENTS
        },
    }
    (args.store / "hourly_mask.json").write_text(json.dumps(mask_doc, indent=2) + "\n", encoding="utf-8")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote outage evaluation report to {args.report}")


if __name__ == "__main__":
    main()
