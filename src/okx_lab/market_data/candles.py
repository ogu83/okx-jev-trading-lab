"""Normalize primary OKX REST 1H candles and cross-check July 2023+ archive minutes."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import time
import zipfile
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path

import httpx
from okx.PublicData import PublicAPI

from .discovery import CANDLES, HOUR
from .funding import download_archive_bytes, format_decimal, iso_to_ms, ms_to_iso
from .instruments import INSTRUMENTS
from .sources import read_public

MINUTE = 60_000
ARCHIVE_OVERLAP_START_YM = "2023-07"
ARCHIVE_VOLUME_WARNING_REL_TOL = Decimal("0.0001")  # 0.01%


@lru_cache(maxsize=131072)
def parse_candle_decimal(value: str, strip_binary64_artifact: bool = False) -> Decimal:
    if not isinstance(value, str):
        raise ValueError("Expected candle numeric field as a string")
    stripped = value.strip()
    if not stripped:
        raise ValueError("Candle numeric field cannot be empty")
    try:
        dec = Decimal(stripped)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid candle numeric field: {value!r}") from exc
    if not dec.is_finite():
        raise ValueError("Expected a finite candle numeric value")
    if strip_binary64_artifact and "." in stripped and len(stripped) - stripped.index(".") - 1 > 10:
        round_trip = Decimal(str(float(stripped)))
        tolerance = Decimal("1e-11") * max(Decimal("1"), abs(round_trip))
        if abs(dec - round_trip) <= tolerance:
            dec = round_trip
    return Decimal("0") if dec.is_zero() else dec


def _validate_ohlcv(
    o: Decimal,
    h: Decimal,
    l: Decimal,
    c: Decimal,
    vol: Decimal,
) -> str | None:
    if o <= 0 or h <= 0 or l <= 0 or c <= 0:
        return "non_positive_price"
    if not (l <= o <= h and l <= c <= h and l <= h):
        return "invalid_ohlc_order"
    if vol < 0:
        return "negative_volume"
    return None


def parse_rest_candle_rows(
    rows: list[list[str]],
    inst_id: str,
    source: str,
    contract_size: Decimal | None = None,
    bar_ms: int = HOUR,
) -> dict:
    valid: list[dict] = []
    defects: list[dict] = []
    unconfirmed_hours: list[int] = []

    for row in rows:
        if not isinstance(row, list) or len(row) < 9:
            defects.append({"inst_id": inst_id, "open_time_ms": None, "reason": "invalid_row", "source": source})
            continue
        try:
            open_ms = int(row[0])
        except (TypeError, ValueError):
            defects.append({"inst_id": inst_id, "open_time_ms": None, "reason": "invalid_timestamp", "source": source})
            continue
        if open_ms % bar_ms != 0:
            defects.append(
                {"inst_id": inst_id, "open_time_ms": open_ms, "reason": "off_grid_timestamp", "source": source}
            )
            continue
        confirm = row[8]
        if confirm == "0":
            unconfirmed_hours.append(open_ms)
            continue
        if confirm != "1":
            defects.append(
                {"inst_id": inst_id, "open_time_ms": open_ms, "reason": "invalid_confirm_flag", "source": source}
            )
            continue
        try:
            o = parse_candle_decimal(row[1])
            h = parse_candle_decimal(row[2])
            l = parse_candle_decimal(row[3])
            c = parse_candle_decimal(row[4])
            vol = parse_candle_decimal(row[5])
            vol_ccy = parse_candle_decimal(row[6]) if row[6] and row[6] != "None" else None
        except ValueError:
            defects.append(
                {"inst_id": inst_id, "open_time_ms": open_ms, "reason": "invalid_numeric", "source": source}
            )
            continue

        ohlcv_err = _validate_ohlcv(o, h, l, c, vol)
        if ohlcv_err is not None:
            defects.append({"inst_id": inst_id, "open_time_ms": open_ms, "reason": ohlcv_err, "source": source})
            continue

        if contract_size is not None and vol_ccy is not None and vol > 0:
            expected_ccy = vol * contract_size
            # Auxiliary volCcy rounds per fill on OKX; 1% catches any ctVal/ctMult scale mismatch (e.g. 10x).
            if abs(vol_ccy - expected_ccy) > Decimal("0.01") * expected_ccy:
                defects.append(
                    {
                        "inst_id": inst_id,
                        "open_time_ms": open_ms,
                        "vol": format_decimal(vol),
                        "vol_ccy": format_decimal(vol_ccy),
                        "expected_vol_ccy": format_decimal(expected_ccy),
                        "reason": "contract_unit_mismatch",
                        "source": source,
                    }
                )
                continue

        valid.append(
            {
                "inst_id": inst_id,
                "open_time_ms": open_ms,
                "close_time_ms": open_ms + bar_ms,
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume_contracts": vol,
                "origin": "rest",
                "source": source,
            }
        )

    return {"rows": valid, "defects": defects, "unconfirmed_hours": unconfirmed_hours}


def parse_archive_minute_csv(
    text: str,
    inst_id: str,
    source: str,
    contract_size: Decimal | None = None,
) -> dict:
    reader = csv.reader(io.StringIO(text))
    try:
        header = [col.strip() for col in next(reader)]
    except StopIteration as exc:
        raise ValueError(f"Empty candlestick CSV in {source}") from exc
    expected_header = [
        "instrument_name",
        "open",
        "high",
        "low",
        "close",
        "vol",
        "vol_ccy",
        "vol_quote",
        "open_time",
        "confirm",
    ]
    if header != expected_header:
        raise ValueError(f"Unexpected candlestick CSV columns {header!r} in {source}")

    valid: list[dict] = []
    defects: list[dict] = []
    matched_count = 0
    other_instrument_count = 0
    confirm_zero_count = 0

    for line_no, cols in enumerate(reader, start=2):
        if not cols:
            continue
        if len(cols) != 10:
            defects.append(
                {
                    "inst_id": inst_id,
                    "open_time_ms": None,
                    "line": line_no,
                    "reason": "invalid_column_count",
                    "source": source,
                }
            )
            continue
        row_inst = cols[0].strip()
        if row_inst != inst_id:
            other_instrument_count += 1
            continue
        matched_count += 1
        try:
            open_ms = int(cols[8].strip())
        except ValueError:
            defects.append(
                {
                    "inst_id": inst_id,
                    "open_time_ms": None,
                    "line": line_no,
                    "reason": "invalid_timestamp",
                    "source": source,
                }
            )
            continue
        if open_ms % MINUTE != 0:
            defects.append(
                {
                    "inst_id": inst_id,
                    "open_time_ms": open_ms,
                    "line": line_no,
                    "reason": "off_minute_grid",
                    "source": source,
                }
            )
            continue
        confirm = cols[9].strip()
        if confirm == "0":
            # OKX historical monthly CSV exports (e.g. 2023-09, 2023-11, 2024-05, 2024-07) emit confirm=0 on closed bars.
            confirm_zero_count += 1
        elif confirm != "1":
            defects.append(
                {
                    "inst_id": inst_id,
                    "open_time_ms": open_ms,
                    "line": line_no,
                    "reason": "invalid_confirm_flag",
                    "source": source,
                }
            )
            continue
        try:
            o = parse_candle_decimal(cols[1], True)
            h = parse_candle_decimal(cols[2], True)
            l = parse_candle_decimal(cols[3], True)
            c = parse_candle_decimal(cols[4], True)
            vol = parse_candle_decimal(cols[5], True)
            raw_vccy = cols[6].strip()
            vol_ccy = parse_candle_decimal(raw_vccy, True) if raw_vccy and raw_vccy != "None" else None
        except ValueError:
            defects.append(
                {
                    "inst_id": inst_id,
                    "open_time_ms": open_ms,
                    "line": line_no,
                    "reason": "invalid_numeric",
                    "source": source,
                }
            )
            continue

        ohlcv_err = _validate_ohlcv(o, h, l, c, vol)
        if ohlcv_err is not None:
            defects.append(
                {
                    "inst_id": inst_id,
                    "open_time_ms": open_ms,
                    "line": line_no,
                    "reason": ohlcv_err,
                    "source": source,
                }
            )
            continue

        if contract_size is not None and vol_ccy is not None and vol > 0:
            expected_ccy = vol * contract_size
            if abs(vol_ccy - expected_ccy) > Decimal("0.01") * expected_ccy:
                defects.append(
                    {
                        "inst_id": inst_id,
                        "open_time_ms": open_ms,
                        "line": line_no,
                        "reason": "contract_unit_mismatch",
                        "source": source,
                    }
                )
                continue

        valid.append(
            {
                "open_time_ms": open_ms,
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume_contracts": vol,
                "source": source,
            }
        )

    return {
        "rows": valid,
        "defects": defects,
        "matched_count": matched_count,
        "other_instrument_count": other_instrument_count,
        "confirm_zero_count": confirm_zero_count,
    }


def parse_archive_minute_zip(
    content: bytes,
    inst_id: str,
    source: str,
    contract_size: Decimal | None = None,
) -> dict:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        csv_names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        if len(csv_names) != 1:
            raise ValueError(f"Expected one CSV in {source}, found {csv_names!r}")
        csv_text = archive.read(csv_names[0]).decode("utf-8-sig")
    return parse_archive_minute_csv(csv_text, inst_id, source, contract_size)


def _compress_missing_minutes(hour_open_ms: int, present_minutes: set[int]) -> list[list[int]]:
    intervals: list[list[int]] = []
    run_start: int | None = None
    for minute_index in range(60):
        ts = hour_open_ms + minute_index * MINUTE
        if ts not in present_minutes:
            if run_start is None:
                run_start = ts
        elif run_start is not None:
            intervals.append([run_start, ts])
            run_start = None
    if run_start is not None:
        intervals.append([run_start, hour_open_ms + HOUR])
    return intervals


def derive_archive_hours(minute_rows: list[dict], inst_id: str) -> dict:
    by_hour: dict[int, dict[int, dict]] = {}
    minute_conflicts: list[dict] = []

    for row in minute_rows:
        m_open = row["open_time_ms"]
        h_open = (m_open // HOUR) * HOUR
        hour_bucket = by_hour.setdefault(h_open, {})
        existing = hour_bucket.get(m_open)
        if existing is not None:
            same = (
                existing["open"] == row["open"]
                and existing["high"] == row["high"]
                and existing["low"] == row["low"]
                and existing["close"] == row["close"]
                and existing["volume_contracts"] == row["volume_contracts"]
            )
            if not same:
                minute_conflicts.append(
                    {
                        "inst_id": inst_id,
                        "minute_open_ms": m_open,
                        "hour_open_ms": h_open,
                        "sources": sorted({existing["source"], row["source"]}),
                    }
                )
                continue
            existing["sources"].add(row["source"])
        else:
            hour_bucket[m_open] = {**row, "sources": {row["source"]}}

    conflict_hours = {c["hour_open_ms"] for c in minute_conflicts}
    complete_hours: dict[int, dict] = {}
    partial_hours: list[dict] = []

    for h_open in sorted(by_hour):
        if h_open in conflict_hours:
            continue
        bucket = by_hour[h_open]
        if len(bucket) == 60:
            ordered = [bucket[h_open + i * MINUTE] for i in range(60)]
            sources: set[str] = set()
            for item in ordered:
                sources.update(item["sources"])
            complete_hours[h_open] = {
                "inst_id": inst_id,
                "open_time_ms": h_open,
                "close_time_ms": h_open + HOUR,
                "open": ordered[0]["open"],
                "high": max(item["high"] for item in ordered),
                "low": min(item["low"] for item in ordered),
                "close": ordered[-1]["close"],
                "volume_contracts": sum((item["volume_contracts"] for item in ordered), Decimal("0")),
                "sources": sorted(sources),
            }
        else:
            sources = set()
            for item in bucket.values():
                sources.update(item["sources"])
            partial_hours.append(
                {
                    "inst_id": inst_id,
                    "open_time_ms": h_open,
                    "present_minutes": len(bucket),
                    "missing_minute_intervals_ms": _compress_missing_minutes(h_open, set(bucket)),
                    "sources": sorted(sources),
                }
            )

    return {
        "complete_hours": complete_hours,
        "partial_hours": partial_hours,
        "minute_conflicts": minute_conflicts,
    }


def _ohlcv_tuple(row: dict) -> tuple[Decimal, Decimal, Decimal, Decimal, Decimal]:
    return (row["open"], row["high"], row["low"], row["close"], row["volume_contracts"])


def _compress_hour_runs(hours: list[int]) -> list[dict]:
    if not hours:
        return []
    runs: list[dict] = []
    start = hours[0]
    prev = hours[0]
    for h in hours[1:]:
        if h == prev + HOUR:
            prev = h
        else:
            end = prev + HOUR
            runs.append(
                {
                    "start_ms": start,
                    "end_ms": end,
                    "start_utc": ms_to_iso(start),
                    "end_utc": ms_to_iso(end),
                    "hour_count": (end - start) // HOUR,
                }
            )
            start = prev = h
    end = prev + HOUR
    runs.append(
        {
            "start_ms": start,
            "end_ms": end,
            "start_utc": ms_to_iso(start),
            "end_utc": ms_to_iso(end),
            "hour_count": (end - start) // HOUR,
        }
    )
    return runs


def reconcile_candles(
    *,
    inst_id: str,
    rest_rows: list[dict],
    window_start_ms: int,
    window_end_ms: int,
    archive_hours: dict | None = None,
    rest_defects: list[dict] | None = None,
    archive_defects: list[dict] | None = None,
) -> dict:
    if window_start_ms % HOUR != 0 or window_end_ms % HOUR != 0 or window_end_ms < window_start_ms:
        raise ValueError("Candle window bounds must lie on the UTC hour grid with end >= start")

    rest_by_hour: dict[int, list[dict]] = {}
    for row in rest_rows:
        rest_by_hour.setdefault(row["open_time_ms"], []).append(row)

    arch_complete = archive_hours["complete_hours"] if archive_hours else {}
    arch_partial = archive_hours["partial_hours"] if archive_hours else []
    arch_min_conflicts = archive_hours["minute_conflicts"] if archive_hours else []
    primary_defects = list(rest_defects or [])
    secondary_defects = list(archive_defects or [])

    normalized_rows: list[dict] = []
    valid_by_hour: dict[int, dict] = {}
    conflicts: list[dict] = []
    warnings: list[dict] = []

    compared_count = 0
    agreed_count = 0
    warning_count = 0
    conflict_count = 0

    for h_open in sorted(rest_by_hour):
        r_obs = rest_by_hour[h_open]
        distinct_rest = {_ohlcv_tuple(o) for o in r_obs}
        rest_sources = sorted({o["source"] for o in r_obs})
        if len(distinct_rest) > 1:
            conflicts.append(
                {
                    "inst_id": inst_id,
                    "open_time_ms": h_open,
                    "kind": "rest_duplicate_conflict",
                    "mismatched_fields": ["ohlcv"],
                    "rest_sources": rest_sources,
                    "archive_sources": [],
                }
            )
            continue

        base = r_obs[0]
        arch_bar = arch_complete.get(h_open)
        if arch_bar is not None:
            compared_count += 1
            fields = ("open", "high", "low", "close", "volume_contracts")
            mismatched = [f for f in fields if base[f] != arch_bar[f]]
            if mismatched:
                base_vol = base["volume_contracts"]
                arch_vol = arch_bar["volume_contracts"]
                max_vol = max(base_vol, arch_vol)
                abs_diff = abs(base_vol - arch_vol)
                is_minor_vol_warning = (
                    mismatched == ["volume_contracts"]
                    and max_vol > 0
                    and abs_diff <= ARCHIVE_VOLUME_WARNING_REL_TOL * max_vol
                )
                if not is_minor_vol_warning:
                    conflict_count += 1
                    conflicts.append(
                        {
                            "inst_id": inst_id,
                            "open_time_ms": h_open,
                            "open_time_utc": ms_to_iso(h_open),
                            "kind": "rest_archive_mismatch",
                            "mismatched_fields": mismatched,
                            "rest": {f: format_decimal(base[f]) for f in fields},
                            "archive": {f: format_decimal(arch_bar[f]) for f in fields},
                            "rest_sources": rest_sources,
                            "archive_sources": arch_bar["sources"],
                        }
                    )
                    continue
                warning_count += 1
                warnings.append(
                    {
                        "inst_id": inst_id,
                        "open_time_ms": h_open,
                        "open_time_utc": ms_to_iso(h_open),
                        "kind": "archive_volume_warning",
                        "rest_volume_contracts": format_decimal(base_vol),
                        "archive_volume_contracts": format_decimal(arch_vol),
                        "abs_diff_contracts": format_decimal(abs_diff),
                        "rel_diff": format_decimal((abs_diff / max_vol).quantize(Decimal("1e-8"))),
                        "rest_sources": rest_sources,
                        "archive_sources": arch_bar["sources"],
                    }
                )
                sources = sorted(set(rest_sources) | set(arch_bar["sources"]))
                overlap_verified = True
            else:
                agreed_count += 1
                sources = sorted(set(rest_sources) | set(arch_bar["sources"]))
                overlap_verified = True
        else:
            sources = rest_sources
            overlap_verified = False

        record = {
            "inst_id": inst_id,
            "open_time_ms": h_open,
            "close_time_ms": h_open + HOUR,
            "open": base["open"],
            "high": base["high"],
            "low": base["low"],
            "close": base["close"],
            "volume_contracts": base["volume_contracts"],
            "primary_origin": "rest",
            "overlap_verified": overlap_verified,
            "sources": sources,
        }
        normalized_rows.append(record)
        valid_by_hour[h_open] = record

    unbacked_archive_hours = sorted(h for h in arch_complete if h not in rest_by_hour)
    expected_count = (window_end_ms - window_start_ms) // HOUR
    conflict_hour_set = {c["open_time_ms"] for c in conflicts}
    missing_hours = [
        ts
        for ts in range(window_start_ms, window_end_ms, HOUR)
        if ts not in valid_by_hour and ts not in conflict_hour_set
    ]
    in_window_conflicts = [
        c for c in conflicts if window_start_ms <= c["open_time_ms"] < window_end_ms
    ]
    in_window_rows = [
        r for r in normalized_rows if window_start_ms <= r["open_time_ms"] < window_end_ms
    ]
    zero_volume_hours = [
        r["open_time_ms"] for r in in_window_rows if r["volume_contracts"] == 0
    ]
    in_window_rest_defects = [
        d
        for d in primary_defects
        if d.get("open_time_ms") is None or window_start_ms <= d["open_time_ms"] < window_end_ms
    ]

    valid = (
        not missing_hours
        and not in_window_conflicts
        and not in_window_rest_defects
        and not arch_min_conflicts
    )

    return {
        "inst_id": inst_id,
        "window_start_ms": window_start_ms,
        "window_end_ms": window_end_ms,
        "rows": normalized_rows,
        "expected_count": expected_count,
        "observed_in_window_count": len(in_window_rows),
        "primary_rest_in_window_count": sum(
            1 for h in rest_by_hour if window_start_ms <= h < window_end_ms
        ),
        "missing_hours": missing_hours,
        "conflict_hours": sorted(c["open_time_ms"] for c in in_window_conflicts),
        "zero_volume_hour_count": len(zero_volume_hours),
        "zero_volume_runs": _compress_hour_runs(zero_volume_hours),
        "warnings": warnings,
        "conflicts": conflicts,
        "rest_defects": primary_defects,
        "archive_defects": secondary_defects,
        "overlap": {
            "complete_hours_compared": compared_count,
            "agreed_count": agreed_count,
            "warning_count": warning_count,
            "conflict_count": conflict_count,
            "partial_archive_hour_count": len(arch_partial),
            "partial_archive_hours": arch_partial,
            "archive_minute_conflict_count": len(arch_min_conflicts),
            "unbacked_archive_hour_count": len(unbacked_archive_hours),
        },
        "valid": valid,
    }


def measure_zero_volume_halt(minute_rows: list[dict]) -> dict:
    ordered = sorted(minute_rows, key=lambda r: r["open_time_ms"])
    best_start: int | None = None
    best_end: int | None = None
    cur_start: int | None = None
    cur_prev: int | None = None

    for row in ordered:
        ts = row["open_time_ms"]
        if row["volume_contracts"] == 0:
            if cur_start is None or (cur_prev is not None and ts != cur_prev + MINUTE):
                cur_start = ts
            cur_prev = ts
            cur_end = ts + MINUTE
            if best_start is None or (cur_end - cur_start) > ((best_end or 0) - best_start):
                best_start, best_end = cur_start, cur_end
        else:
            cur_start = None
            cur_prev = None

    if best_start is None or best_end is None:
        return {"start_ms": None, "end_ms": None, "duration_minutes": 0, "affected_hour_count": 0}

    affected_start = (best_start // HOUR) * HOUR
    affected_end = ((best_end + HOUR - 1) // HOUR) * HOUR
    return {
        "start_ms": best_start,
        "end_ms": best_end,
        "start_utc": ms_to_iso(best_start),
        "end_utc": ms_to_iso(best_end),
        "duration_minutes": (best_end - best_start) // MINUTE,
        "affected_hours_start_ms": affected_start,
        "affected_hours_end_ms": affected_end,
        "affected_hours_start_utc": ms_to_iso(affected_start),
        "affected_hours_end_utc": ms_to_iso(affected_end),
        "affected_hour_count": (affected_end - affected_start) // HOUR,
    }


def fetch_rest_candles(
    client: httpx.Client,
    inst_id: str,
    *,
    as_of_ms: int,
    stop_before_ms: int,
    bar: str = "1H",
    bar_ms: int = HOUR,
    contract_size: Decimal | None = None,
    sleep=time.sleep,
) -> dict:
    cursor = as_of_ms + bar_ms
    pages: list[dict] = []
    raw_pages: list[dict] = []
    all_rows: list[dict] = []
    all_defects: list[dict] = []
    unconfirmed: list[int] = []
    oldest: int | None = None

    while True:
        params = {"instId": inst_id, "bar": bar, "limit": "300", "after": str(cursor)}
        page, response = read_public(client, CANDLES, params, sleep)
        raw_body = response.content if response is not None else b""
        sha256 = hashlib.sha256(raw_body).hexdigest() if raw_body else None
        data = page.pop("data", None)
        page_index = len(pages)
        source = f"rest:{inst_id}:{bar}:page-{page_index}#{sha256 or 'none'}"

        if "error" in page or data is None:
            pages.append({**page, "count": 0, "oldest": None, "newest": None, "sha256": sha256})
            termination = "inconclusive"
            break

        raw_pages.append({"index": page_index, "params": params, "at": page["at"], "sha256": sha256, "data": data})
        parsed = parse_rest_candle_rows(data, inst_id, source, contract_size=contract_size, bar_ms=bar_ms)
        all_rows.extend(parsed["rows"])
        all_defects.extend(parsed["defects"])
        unconfirmed.extend(parsed["unconfirmed_hours"])

        raw_stamps = []
        for row in data:
            if isinstance(row, list) and row:
                try:
                    raw_stamps.append(int(row[0]))
                except (TypeError, ValueError):
                    pass
        page_oldest = min(raw_stamps, default=None)
        page_newest = max(raw_stamps, default=None)
        pages.append(
            {
                **page,
                "count": len(data),
                "oldest": page_oldest,
                "newest": page_newest,
                "sha256": sha256,
            }
        )
        if page_oldest is None:
            termination = "empty"
            break
        if oldest is not None and page_oldest >= oldest:
            termination = "repeated_page"
            break
        oldest = page_oldest
        if oldest < stop_before_ms:
            termination = "reached_stop"
            break
        cursor = oldest

    return {
        "inst_id": inst_id,
        "bar": bar,
        "as_of_ms": as_of_ms,
        "stop_before_ms": stop_before_ms,
        "termination": termination,
        "oldest": oldest,
        "newest": pages[0]["newest"] if pages else None,
        "page_count": len(pages),
        "pages": pages,
        "raw_pages": raw_pages,
        "rows": all_rows,
        "defects": all_defects,
        "unconfirmed_hours": sorted(set(unconfirmed)),
    }


def _deduplicated_candle_archives(discovery_doc: dict, inst_id: str, min_ym: str = ARCHIVE_OVERLAP_START_YM) -> list[dict]:
    prefix = f"{inst_id}-candlesticks-"
    by_name: dict[str, dict] = {}
    for listing in discovery_doc["instruments"][inst_id]["archives"]:
        if listing["params"].get("module") != "2":
            continue
        for item in listing.get("files", []):
            fname = item["filename"]
            ym = fname.removeprefix(prefix).removesuffix(".zip")
            if ym >= min_ym:
                by_name.setdefault(fname, item)
    return [by_name[name] for name in sorted(by_name)]


def _contract_sizes_from_manifest(manifest_path: Path) -> dict[str, Decimal]:
    manifest = json.loads(manifest_path.read_bytes())
    sizes: dict[str, Decimal] = {}
    for inst_id in INSTRUMENTS:
        terms = manifest["instruments"][inst_id]["terms"]
        sizes[inst_id] = Decimal(terms["ctVal"]) * Decimal(terms["ctMult"])
    return sizes


def acquire_or_load_candle_store(
    *,
    store: Path,
    manifest_path: Path,
    discovery_path: Path | None,
    window_start_ms: int,
    offline: bool,
) -> dict:
    store_manifest = store / "manifest.json"
    if offline:
        if not store_manifest.exists():
            raise FileNotFoundError(f"Offline candle store manifest not found: {store_manifest}")
        return json.loads(store_manifest.read_bytes())

    if discovery_path is None:
        raise ValueError("--discovery is required when acquiring candle inputs")
    discovery_doc = json.loads(discovery_path.read_bytes())
    contract_sizes = _contract_sizes_from_manifest(manifest_path)
    as_of_ms = int(time.time() * 1000)
    store.mkdir(parents=True, exist_ok=True)
    existing = json.loads(store_manifest.read_bytes()) if store_manifest.exists() else None

    dec18_start_ms = iso_to_ms("2022-12-18T07:00:00+00:00")
    dec18_end_ms = iso_to_ms("2022-12-18T20:00:00+00:00")
    manifest_instruments: dict[str, dict] = {}

    with PublicAPI(flag="0") as okx_client, httpx.Client(timeout=60.0, follow_redirects=True) as cdn_client:
        for inst_id in INSTRUMENTS:
            inst_dir = store / inst_id
            arch_dir = inst_dir / "archives"
            arch_dir.mkdir(parents=True, exist_ok=True)
            c_size = contract_sizes[inst_id]

            rest_1h = fetch_rest_candles(
                okx_client,
                inst_id,
                as_of_ms=as_of_ms,
                stop_before_ms=window_start_ms,
                bar="1H",
                bar_ms=HOUR,
                contract_size=c_size,
            )
            if rest_1h["termination"] not in {"reached_stop", "empty"}:
                raise ValueError(f"{inst_id} REST 1H pagination terminated as {rest_1h['termination']}")
            rest_1h_path = inst_dir / "rest_1h_pages.json"
            rest_1h_bytes = (json.dumps(rest_1h["raw_pages"]) + "\n").encode("utf-8")
            rest_1h_path.write_bytes(rest_1h_bytes)

            dec18_1m = fetch_rest_candles(
                okx_client,
                inst_id,
                as_of_ms=dec18_end_ms,
                stop_before_ms=dec18_start_ms,
                bar="1m",
                bar_ms=MINUTE,
                contract_size=c_size,
            )
            if dec18_1m["termination"] not in {"reached_stop", "empty"}:
                raise ValueError(f"{inst_id} Dec 18 1m pagination terminated as {dec18_1m['termination']}")
            dec18_path = inst_dir / "dec18_2022_1m_pages.json"
            dec18_bytes = (json.dumps(dec18_1m["raw_pages"]) + "\n").encode("utf-8")
            dec18_path.write_bytes(dec18_bytes)

            prev_files = (
                {f["filename"]: f for f in existing["instruments"].get(inst_id, {}).get("archives", [])}
                if existing
                else {}
            )
            archive_entries: list[dict] = []
            for item in _deduplicated_candle_archives(discovery_doc, inst_id):
                fname = item["filename"]
                dest = arch_dir / fname
                cached = prev_files.get(fname)
                if cached and dest.exists() and hashlib.sha256(dest.read_bytes()).hexdigest() == cached["sha256"]:
                    archive_entries.append(cached)
                    continue
                dl = download_archive_bytes(cdn_client, item["url"])
                if "error" in dl:
                    raise ValueError(f"Failed downloading {fname}: {dl['error']}")
                dest.write_bytes(dl["content"])
                archive_entries.append(
                    {
                        "filename": fname,
                        "url": item["url"],
                        "path": dest.relative_to(store).as_posix(),
                        "retrieved_at": dl["at"],
                        "sha256": dl["sha256"],
                        "size_bytes": dl["size_bytes"],
                        "attempts": dl["attempts"],
                    }
                )

            manifest_instruments[inst_id] = {
                "contract_size": format_decimal(c_size),
                "rest_1h": {
                    "path": rest_1h_path.relative_to(store).as_posix(),
                    "sha256": hashlib.sha256(rest_1h_bytes).hexdigest(),
                    "termination": rest_1h["termination"],
                    "page_count": rest_1h["page_count"],
                    "oldest": rest_1h["oldest"],
                    "newest": rest_1h["newest"],
                },
                "dec18_2022_1m": {
                    "path": dec18_path.relative_to(store).as_posix(),
                    "sha256": hashlib.sha256(dec18_bytes).hexdigest(),
                    "termination": dec18_1m["termination"],
                    "page_count": dec18_1m["page_count"],
                },
                "archives": archive_entries,
            }

    manifest_doc = {
        "schema_version": 1,
        "as_of_ms": as_of_ms,
        "updated_at": datetime.now(UTC).isoformat(),
        "instrument_manifest": manifest_path.as_posix(),
        "discovery_source": discovery_path.as_posix(),
        "window_start_ms": window_start_ms,
        "instruments": manifest_instruments,
    }
    store_manifest.write_text(json.dumps(manifest_doc, indent=2) + "\n", encoding="utf-8")
    return manifest_doc


def build_candle_review_report(store: Path, store_manifest: dict, window_start_ms: int) -> dict:
    as_of_ms = int(store_manifest["as_of_ms"])
    latest_closed_hour_ms = (as_of_ms // HOUR) * HOUR
    dec18_lo = iso_to_ms("2022-12-18T07:00:00+00:00")
    dec18_hi = iso_to_ms("2022-12-18T20:00:00+00:00")

    instruments_report: dict[str, dict] = {}
    dec18_intervals_ms: list[tuple[int, int]] = []

    for inst_id in INSTRUMENTS:
        meta = store_manifest["instruments"][inst_id]
        c_size = Decimal(meta["contract_size"])

        r1h_path = store / meta["rest_1h"]["path"]
        r1h_bytes = r1h_path.read_bytes()
        if hashlib.sha256(r1h_bytes).hexdigest() != meta["rest_1h"]["sha256"]:
            raise ValueError(f"Checksum mismatch for {r1h_path}")
        rest_rows: list[dict] = []
        rest_defects: list[dict] = []
        unconfirmed_hours: list[int] = []
        for page in json.loads(r1h_bytes):
            src = f"rest:{inst_id}:1H:page-{page['index']}#{page['sha256']}"
            parsed = parse_rest_candle_rows(page["data"], inst_id, src, contract_size=c_size, bar_ms=HOUR)
            rest_rows.extend(parsed["rows"])
            rest_defects.extend(parsed["defects"])
            unconfirmed_hours.extend(parsed["unconfirmed_hours"])

        d18_path = store / meta["dec18_2022_1m"]["path"]
        d18_bytes = d18_path.read_bytes()
        if hashlib.sha256(d18_bytes).hexdigest() != meta["dec18_2022_1m"]["sha256"]:
            raise ValueError(f"Checksum mismatch for {d18_path}")
        d18_rows: list[dict] = []
        for page in json.loads(d18_bytes):
            src = f"rest:{inst_id}:1m:page-{page['index']}#{page['sha256']}"
            parsed_1m = parse_rest_candle_rows(page["data"], inst_id, src, contract_size=c_size, bar_ms=MINUTE)
            d18_rows.extend(
                r for r in parsed_1m["rows"] if dec18_lo <= r["open_time_ms"] < dec18_hi
            )
        d18_dedup = {r["open_time_ms"]: r for r in d18_rows}
        dec18_halt = measure_zero_volume_halt(list(d18_dedup.values()))
        if dec18_halt["start_ms"] is not None and dec18_halt["end_ms"] is not None:
            dec18_intervals_ms.append((dec18_halt["start_ms"], dec18_halt["end_ms"]))

        archive_minutes: list[dict] = []
        archive_defects: list[dict] = []
        archive_confirm_zero_count = 0
        for arch_meta in meta["archives"]:
            zpath = store / arch_meta["path"]
            zbytes = zpath.read_bytes()
            if hashlib.sha256(zbytes).hexdigest() != arch_meta["sha256"]:
                raise ValueError(f"Checksum mismatch for {zpath}")
            src = f"archive:{arch_meta['filename']}#{arch_meta['sha256']}"
            parsed_arch = parse_archive_minute_zip(zbytes, inst_id, src, contract_size=c_size)
            archive_minutes.extend(parsed_arch["rows"])
            archive_defects.extend(parsed_arch["defects"])
            archive_confirm_zero_count += parsed_arch["confirm_zero_count"]

        arch_hours = derive_archive_hours(archive_minutes, inst_id)
        reconciled = reconcile_candles(
            inst_id=inst_id,
            rest_rows=rest_rows,
            window_start_ms=window_start_ms,
            window_end_ms=latest_closed_hour_ms,
            archive_hours=arch_hours,
            rest_defects=rest_defects,
            archive_defects=archive_defects,
        )

        leap_start = iso_to_ms("2024-02-29T00:00:00+00:00")
        leap_end = iso_to_ms("2024-03-01T00:00:00+00:00")
        leap_count = sum(1 for r in reconciled["rows"] if leap_start <= r["open_time_ms"] < leap_end)

        instruments_report[inst_id] = {
            "contract_size": format_decimal(c_size),
            "rest_1h_page_count": meta["rest_1h"]["page_count"],
            "archive_overlap_file_count": len(meta["archives"]),
            "archive_minute_row_count": len(archive_minutes),
            "window_start_utc": ms_to_iso(window_start_ms),
            "window_end_utc": ms_to_iso(latest_closed_hour_ms),
            "expected_count": reconciled["expected_count"],
            "primary_rest_in_window_count": reconciled["primary_rest_in_window_count"],
            "observed_in_window_count": reconciled["observed_in_window_count"],
            "leap_day_2024_02_29_bar_count": leap_count,
            "unconfirmed_skipped_utc": [ms_to_iso(t) for t in sorted(set(unconfirmed_hours))],
            "missing_hours_utc": [ms_to_iso(t) for t in reconciled["missing_hours"]],
            "conflict_hours_utc": [ms_to_iso(t) for t in reconciled["conflict_hours"]],
            "zero_volume_hour_count": reconciled["zero_volume_hour_count"],
            "zero_volume_runs": reconciled["zero_volume_runs"],
            "dec18_2022_trading_halt": dec18_halt,
            "overlap": {
                "complete_hours_compared": reconciled["overlap"]["complete_hours_compared"],
                "agreed_count": reconciled["overlap"]["agreed_count"],
                "warning_count": reconciled["overlap"]["warning_count"],
                "conflict_count": reconciled["overlap"]["conflict_count"],
                "partial_archive_hour_count": reconciled["overlap"]["partial_archive_hour_count"],
                "partial_archive_hours": [
                    {
                        "open_time_utc": ms_to_iso(p["open_time_ms"]),
                        "present_minutes": p["present_minutes"],
                        "missing_minute_intervals_utc": [
                            [ms_to_iso(a), ms_to_iso(b)] for a, b in p["missing_minute_intervals_ms"]
                        ],
                    }
                    for p in reconciled["overlap"]["partial_archive_hours"]
                ],
                "archive_minute_conflict_count": reconciled["overlap"]["archive_minute_conflict_count"],
                "unbacked_archive_hour_count": reconciled["overlap"]["unbacked_archive_hour_count"],
            },
            "warnings": reconciled["warnings"],
            "conflicts": reconciled["conflicts"],
            "rest_defects": reconciled["rest_defects"],
            "archive_defect_count": len(reconciled["archive_defects"]),
            "archive_confirm_zero_minute_count": archive_confirm_zero_count,
            "valid": reconciled["valid"],
        }

    merged_dec18 = None
    if dec18_intervals_ms:
        u_start = min(a for a, _ in dec18_intervals_ms)
        u_end = max(b for _, b in dec18_intervals_ms)
        h_start = (u_start // HOUR) * HOUR
        h_end = ((u_end + HOUR - 1) // HOUR) * HOUR
        merged_dec18 = {
            "start_ms": u_start,
            "end_ms": u_end,
            "start_utc": ms_to_iso(u_start),
            "end_utc": ms_to_iso(u_end),
            "duration_minutes": (u_end - u_start) // MINUTE,
            "duration_hours": round((u_end - u_start) / HOUR, 4),
            "affected_hours_start_utc": ms_to_iso(h_start),
            "affected_hours_end_utc": ms_to_iso(h_end),
            "affected_hour_count_per_instrument": (h_end - h_start) // HOUR,
        }

    return {
        "schema_version": 1,
        "as_of_ms": as_of_ms,
        "as_of_utc": ms_to_iso(as_of_ms),
        "latest_closed_hour_utc": ms_to_iso(latest_closed_hour_ms),
        "store": store.as_posix(),
        "dec18_2022_merged_trading_halt": merged_dec18,
        "instruments": instruments_report,
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path, help="Task 1 instrument manifest.json")
    parser.add_argument("--discovery", type=Path, help="Path to discovery-review.json")
    parser.add_argument("--store", required=True, type=Path, help="Directory for cached candle inputs")
    parser.add_argument("--report", required=True, type=Path, help="Output JSON report path")
    parser.add_argument(
        "--window-start",
        default="2022-03-01T00:00:00+00:00",
        help="Approved UTC window start ISO-8601 timestamp",
    )
    parser.add_argument("--offline", action="store_true", help="Reproduce strictly from --store without network")
    args = parser.parse_args(argv)

    window_start_ms = iso_to_ms(args.window_start)
    store_manifest = acquire_or_load_candle_store(
        store=args.store,
        manifest_path=args.manifest,
        discovery_path=args.discovery,
        window_start_ms=window_start_ms,
        offline=args.offline,
    )
    report = build_candle_review_report(args.store, store_manifest, window_start_ms)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote candle review report to {args.report}")


if __name__ == "__main__":
    main()
