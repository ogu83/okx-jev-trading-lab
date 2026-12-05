"""Reconcile OKX realized funding from official archives and public REST."""

from __future__ import annotations

import argparse
import calendar
import csv
import hashlib
import io
import json
import time
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterable

import httpx
from okx.PublicData import PublicAPI

from .discovery import FUNDING, HOUR
from .instruments import INSTRUMENTS
from .sources import read_public

VALID_INTERVAL_HOURS = frozenset({1, 2, 4, 6, 8, 12, 24})
DEFAULT_MAX_JITTER_MS = 120_000


@dataclass(frozen=True)
class ScheduleRule:
    effective_from_ms: int
    interval_hours: int
    source: str


@dataclass(frozen=True)
class ScheduleException:
    scheduled_time_ms: int
    actual_settlement_time_ms: int
    inst_ids: tuple[str, ...]
    source: str
    reason: str


DEFAULT_SCHEDULE: tuple[ScheduleRule, ...] = (
    ScheduleRule(
        effective_from_ms=0,
        interval_hours=8,
        source="https://www.okx.com/docs-v5/en/#public-data-rest-api-get-funding-rate-history",
    ),
)

DEFAULT_SCHEDULE_EXCEPTIONS: tuple[ScheduleException, ...] = (
    ScheduleException(
        scheduled_time_ms=1671379200000,  # 2022-12-18T16:00:00Z
        actual_settlement_time_ms=1671389640000,  # 2022-12-18T18:54:00Z
        inst_ids=("BTC-USDT-SWAP", "ETH-USDT-SWAP"),
        source="https://www.okx.com/support/hc/en-us/articles/11552626661901",
        reason=(
            "OKX Dec 18, 2022 Alibaba Cloud HK Zone C outage delayed the 16:00Z funding "
            "settlement until trading resumption at 18:54Z"
        ),
    ),
)


def ms_to_iso(ts_ms: int | None) -> str | None:
    if ts_ms is None:
        return None
    return datetime.fromtimestamp(ts_ms / 1000, UTC).isoformat()


def iso_to_ms(value: str) -> int:
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("Timestamps require an explicit UTC offset")
    return int(stamp.astimezone(UTC).timestamp() * 1000)


def format_decimal(value: Decimal) -> str:
    normalized = value.normalize()
    text = format(normalized, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in {"", "-0"} else text


def parse_realized_rate(value: str) -> Decimal:
    if not isinstance(value, str):
        raise ValueError("Expected realized funding rate as a string")
    stripped = value.strip()
    if not stripped:
        raise ValueError("Realized funding rate cannot be empty")
    try:
        rate = Decimal(stripped)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid realized funding rate: {value!r}") from exc
    if not rate.is_finite():
        raise ValueError("Expected a finite realized funding rate")
    return Decimal("0") if rate.is_zero() else rate


def three_month_cutoff_ms(as_of_ms: int) -> int:
    end = datetime.fromtimestamp(as_of_ms / 1000, UTC)
    year, month_index = divmod(end.year * 12 + end.month - 4, 12)
    month = month_index + 1
    day = min(end.day, calendar.monthrange(year, month)[1])
    return int(end.replace(year=year, month=month, day=day).timestamp() * 1000)


def validate_schedule_rules(rules: Iterable[ScheduleRule], window_start_ms: int) -> list[ScheduleRule]:
    ordered = list(rules)
    if not ordered:
        raise ValueError("At least one funding schedule rule is required")
    previous_start = -1
    for rule in ordered:
        if rule.effective_from_ms < 0 or rule.effective_from_ms <= previous_start:
            raise ValueError("Schedule rules must have non-negative, strictly increasing effective times")
        if rule.interval_hours not in VALID_INTERVAL_HOURS:
            raise ValueError(f"Unsupported funding interval hours: {rule.interval_hours}")
        if not isinstance(rule.source, str) or not rule.source.strip():
            raise ValueError("Each schedule rule requires non-empty supporting source evidence")
        previous_start = rule.effective_from_ms
    if ordered[0].effective_from_ms > window_start_ms:
        raise ValueError("Schedule rules do not cover the start of the requested window")
    return ordered


def active_rule_at(ts_ms: int, rules: list[ScheduleRule]) -> ScheduleRule:
    chosen = rules[0]
    for rule in rules:
        if rule.effective_from_ms <= ts_ms:
            chosen = rule
        else:
            break
    return chosen


def expected_schedule_slots(
    window_start_ms: int,
    window_end_ms: int,
    rules: list[ScheduleRule],
) -> list[int]:
    if window_end_ms < window_start_ms:
        raise ValueError("window_end_ms must be >= window_start_ms")
    slots: list[int] = []
    for index, rule in enumerate(rules):
        seg_start = max(window_start_ms, rule.effective_from_ms)
        seg_end = window_end_ms if index + 1 == len(rules) else min(window_end_ms, rules[index + 1].effective_from_ms)
        if seg_start >= seg_end:
            continue
        step_ms = rule.interval_hours * HOUR
        first_slot = ((seg_start + step_ms - 1) // step_ms) * step_ms
        slot = first_slot
        while slot < seg_end:
            slots.append(slot)
            slot += step_ms
    return slots


def validate_schedule_exceptions(
    exceptions: Iterable[ScheduleException],
    inst_id: str,
) -> dict[int, ScheduleException]:
    by_actual: dict[int, ScheduleException] = {}
    seen_scheduled: set[int] = set()
    for exc in exceptions:
        if not exc.inst_ids or not isinstance(exc.source, str) or not exc.source.strip():
            raise ValueError("Each schedule exception requires instrument IDs and an official source")
        if not isinstance(exc.reason, str) or not exc.reason.strip():
            raise ValueError("Each schedule exception requires a documented reason")
        if exc.actual_settlement_time_ms < exc.scheduled_time_ms:
            raise ValueError("Schedule exception actual settlement time cannot precede scheduled time")
        if inst_id not in exc.inst_ids:
            continue
        if exc.actual_settlement_time_ms in by_actual or exc.scheduled_time_ms in seen_scheduled:
            raise ValueError(f"Duplicate funding schedule exception for {inst_id}")
        by_actual[exc.actual_settlement_time_ms] = exc
        seen_scheduled.add(exc.scheduled_time_ms)
    return by_actual


def match_schedule_slot(
    funding_time_ms: int,
    rules: list[ScheduleRule],
    max_jitter_ms: int = DEFAULT_MAX_JITTER_MS,
    exceptions_by_actual: dict[int, ScheduleException] | None = None,
) -> tuple[int | None, int | None, ScheduleException | None]:
    if exceptions_by_actual and funding_time_ms in exceptions_by_actual:
        exc = exceptions_by_actual[funding_time_ms]
        return exc.scheduled_time_ms, funding_time_ms - exc.scheduled_time_ms, exc
    if funding_time_ms < rules[0].effective_from_ms:
        return None, None, None
    rule = active_rule_at(funding_time_ms, rules)
    step_ms = rule.interval_hours * HOUR
    candidate_slot = (funding_time_ms // step_ms) * step_ms
    if candidate_slot < rules[0].effective_from_ms:
        return None, None, None
    slot_rule = active_rule_at(candidate_slot, rules)
    if slot_rule != rule:
        candidate_slot = rule.effective_from_ms + ((funding_time_ms - rule.effective_from_ms) // step_ms) * step_ms
    offset_ms = funding_time_ms - candidate_slot
    if 0 <= offset_ms <= max_jitter_ms:
        return candidate_slot, offset_ms, None
    return None, None, None


def parse_rest_funding_rows(
    rows: list[dict],
    inst_id: str,
    source: str,
) -> tuple[list[dict], list[dict]]:
    valid: list[dict] = []
    defects: list[dict] = []
    for row in rows:
        if not isinstance(row, dict):
            defects.append({"inst_id": inst_id, "funding_time_ms": None, "reason": "invalid_row", "source": source})
            continue
        row_inst = row.get("instId")
        row_type = row.get("instType")
        raw_ts = row.get("fundingTime")
        try:
            ts_ms = int(raw_ts)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            defects.append(
                {"inst_id": inst_id, "funding_time_ms": None, "reason": "invalid_timestamp", "source": source}
            )
            continue
        if row_inst != inst_id or (row_type is not None and row_type != "SWAP"):
            defects.append(
                {
                    "inst_id": inst_id,
                    "observed_inst_id": row_inst,
                    "funding_time_ms": ts_ms,
                    "reason": "unexpected_instrument",
                    "source": source,
                }
            )
            continue
        raw_realized = row.get("realizedRate")
        raw_forecast = row.get("fundingRate")
        if not isinstance(raw_realized, str) or not raw_realized.strip():
            has_forecast = isinstance(raw_forecast, str) and bool(raw_forecast.strip())
            reason = "forecast_only" if has_forecast else "missing_realized_rate"
            defects.append({"inst_id": inst_id, "funding_time_ms": ts_ms, "reason": reason, "source": source})
            continue
        try:
            rate = parse_realized_rate(raw_realized)
        except ValueError:
            defects.append(
                {
                    "inst_id": inst_id,
                    "funding_time_ms": ts_ms,
                    "raw_rate": raw_realized,
                    "reason": "invalid_realized_rate",
                    "source": source,
                }
            )
            continue
        valid.append(
            {
                "inst_id": inst_id,
                "funding_time_ms": ts_ms,
                "settlement_time_ms": ts_ms,
                "realized_rate": rate,
                "raw_rate": raw_realized,
                "origin": "rest",
                "source": source,
            }
        )
    return valid, defects


def parse_archive_funding_csv(text: str, inst_id: str, source: str) -> dict:
    reader = csv.reader(io.StringIO(text))
    try:
        header = [col.strip() for col in next(reader)]
    except StopIteration as exc:
        raise ValueError(f"Empty funding CSV in {source}") from exc
    if header != ["instrument_name", "funding_rate", "funding_time"]:
        raise ValueError(f"Unexpected funding CSV columns {header!r} in {source}")

    valid: list[dict] = []
    defects: list[dict] = []
    matched_count = 0
    other_instrument_count = 0

    for line_no, cols in enumerate(reader, start=2):
        if not cols or all(not c.strip() for c in cols):
            continue
        if len(cols) != 3:
            defects.append(
                {
                    "inst_id": inst_id,
                    "funding_time_ms": None,
                    "line": line_no,
                    "reason": "invalid_column_count",
                    "source": source,
                }
            )
            continue
        row_inst, raw_rate, raw_ts = (c.strip() for c in cols)
        if row_inst != inst_id:
            other_instrument_count += 1
            continue
        matched_count += 1
        try:
            ts_ms = int(raw_ts)
        except ValueError:
            defects.append(
                {
                    "inst_id": inst_id,
                    "funding_time_ms": None,
                    "line": line_no,
                    "reason": "invalid_timestamp",
                    "source": source,
                }
            )
            continue
        if not raw_rate:
            defects.append(
                {
                    "inst_id": inst_id,
                    "funding_time_ms": ts_ms,
                    "line": line_no,
                    "reason": "missing_realized_rate",
                    "source": source,
                }
            )
            continue
        try:
            rate = parse_realized_rate(raw_rate)
        except ValueError:
            defects.append(
                {
                    "inst_id": inst_id,
                    "funding_time_ms": ts_ms,
                    "raw_rate": raw_rate,
                    "line": line_no,
                    "reason": "invalid_realized_rate",
                    "source": source,
                }
            )
            continue
        valid.append(
            {
                "inst_id": inst_id,
                "funding_time_ms": ts_ms,
                "settlement_time_ms": ts_ms,
                "realized_rate": rate,
                "raw_rate": raw_rate,
                "origin": "archive",
                "source": source,
            }
        )
    return {
        "rows": valid,
        "defects": defects,
        "matched_count": matched_count,
        "other_instrument_count": other_instrument_count,
    }


def parse_archive_funding_zip(content: bytes, inst_id: str, source: str) -> dict:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        csv_names = [name for name in archive.namelist() if name.lower().endswith(".csv")]
        if len(csv_names) != 1:
            raise ValueError(f"Expected exactly one CSV in {source}, found {csv_names!r}")
        csv_text = archive.read(csv_names[0]).decode("utf-8-sig")
    return parse_archive_funding_csv(csv_text, inst_id, source)


def _rate_sign(rate: Decimal) -> int:
    if rate > 0:
        return 1
    if rate < 0:
        return -1
    return 0


def reconcile_funding(
    *,
    inst_id: str,
    archive_rows: list[dict],
    rest_rows: list[dict],
    as_of_ms: int,
    window_start_ms: int,
    window_end_ms: int,
    schedule_rules: Iterable[ScheduleRule] = DEFAULT_SCHEDULE,
    schedule_exceptions: Iterable[ScheduleException] = DEFAULT_SCHEDULE_EXCEPTIONS,
    max_jitter_ms: int = DEFAULT_MAX_JITTER_MS,
    parse_defects: Iterable[dict] = (),
) -> dict:
    rules = validate_schedule_rules(schedule_rules, window_start_ms)
    exceptions_by_actual = validate_schedule_exceptions(schedule_exceptions, inst_id)
    cutoff_ms = three_month_cutoff_ms(as_of_ms)
    defects = list(parse_defects)

    by_slot: dict[int, list[dict]] = {}
    off_schedule_raw: list[dict] = []

    for row in archive_rows:
        slot_ms, offset_ms, matched_exc = match_schedule_slot(
            row["funding_time_ms"], rules, max_jitter_ms, exceptions_by_actual
        )
        tagged = {
            **row,
            "role": "archive_primary",
            "scheduled_time_ms": slot_ms,
            "execution_offset_ms": offset_ms,
            "schedule_exception": matched_exc,
        }
        if slot_ms is None:
            off_schedule_raw.append(tagged)
        else:
            by_slot.setdefault(slot_ms, []).append(tagged)

    for row in rest_rows:
        role = "rest_primary" if row["funding_time_ms"] >= cutoff_ms else "rest_cross_check_only"
        slot_ms, offset_ms, matched_exc = match_schedule_slot(
            row["funding_time_ms"], rules, max_jitter_ms, exceptions_by_actual
        )
        tagged = {
            **row,
            "role": role,
            "scheduled_time_ms": slot_ms,
            "execution_offset_ms": offset_ms,
            "schedule_exception": matched_exc,
        }
        if slot_ms is None:
            if role == "rest_primary":
                off_schedule_raw.append(tagged)
        else:
            by_slot.setdefault(slot_ms, []).append(tagged)

    normalized_rows: list[dict] = []
    valid_by_slot: dict[int, dict] = {}
    conflicts: list[dict] = []
    unbacked_extra_rest: list[dict] = []

    compared_count = 0
    agreed_count = 0
    within_retention_agreed = 0
    extra_retention_agreed = 0
    conflict_count = 0
    sign_mismatch_count = 0

    for slot_ms in sorted(by_slot):
        obs = by_slot[slot_ms]
        arch_obs = [o for o in obs if o["origin"] == "archive"]
        rest_primary_obs = [o for o in obs if o["role"] == "rest_primary"]
        rest_extra_obs = [o for o in obs if o["role"] == "rest_cross_check_only"]
        rest_obs = rest_primary_obs + rest_extra_obs

        if not arch_obs and not rest_primary_obs:
            unbacked_extra_rest.extend(
                {
                    "inst_id": inst_id,
                    "scheduled_time_ms": slot_ms,
                    "funding_time_ms": o["funding_time_ms"],
                    "realized_rate": o["realized_rate"],
                    "source": o["source"],
                }
                for o in rest_extra_obs
            )
            continue

        has_both = bool(arch_obs and rest_obs)
        if has_both:
            compared_count += 1

        distinct_rates = {o["realized_rate"] for o in obs}
        if len(distinct_rates) > 1:
            signs = {_rate_sign(r) for r in distinct_rates}
            sign_mismatch = len(signs) > 1
            if has_both:
                conflict_count += 1
                if sign_mismatch:
                    sign_mismatch_count += 1
            conflicts.append(
                {
                    "inst_id": inst_id,
                    "scheduled_time_ms": slot_ms,
                    "rates": [format_decimal(r) for r in sorted(distinct_rates)],
                    "sign_mismatch": sign_mismatch,
                    "observations": [
                        {
                            "origin": o["origin"],
                            "role": o["role"],
                            "funding_time_ms": o["funding_time_ms"],
                            "rate": format_decimal(o["realized_rate"]),
                            "raw_rate": o["raw_rate"],
                            "source": o["source"],
                        }
                        for o in obs
                    ],
                }
            )
            continue

        rate = next(iter(distinct_rates))
        if has_both:
            agreed_count += 1
            if rest_primary_obs:
                within_retention_agreed += 1
            else:
                extra_retention_agreed += 1

        settlement_time_ms = max(o["settlement_time_ms"] for o in obs)
        exc_objs = {o["schedule_exception"] for o in obs if o["schedule_exception"] is not None}
        matched_exc = next(iter(exc_objs), None)
        record = {
            "inst_id": inst_id,
            "scheduled_time_ms": slot_ms,
            "settlement_time_ms": settlement_time_ms,
            "execution_offset_ms": settlement_time_ms - slot_ms,
            "realized_rate": rate,
            "primary_origin": "archive" if arch_obs else "rest",
            "overlap_verified": has_both,
            "schedule_exception_source": matched_exc.source if matched_exc else None,
            "sources": sorted({o["source"] for o in obs}),
        }
        normalized_rows.append(record)
        valid_by_slot[slot_ms] = record

    off_by_time: dict[int, list[dict]] = {}
    for item in off_schedule_raw:
        off_by_time.setdefault(item["settlement_time_ms"], []).append(item)
    off_schedule_settlements = []
    for ts_ms in sorted(off_by_time):
        group = off_by_time[ts_ms]
        rates = {g["realized_rate"] for g in group}
        off_schedule_settlements.append(
            {
                "inst_id": inst_id,
                "settlement_time_ms": ts_ms,
                "rates": [format_decimal(r) for r in sorted(rates)],
                "sources": sorted({g["source"] for g in group}),
            }
        )

    expected_slots = expected_schedule_slots(window_start_ms, window_end_ms, rules)
    missing_settlements = [slot for slot in expected_slots if slot not in valid_by_slot]
    in_window_rows = [r for r in normalized_rows if window_start_ms <= r["scheduled_time_ms"] < window_end_ms]
    non_exception_in_window = [r for r in in_window_rows if r["schedule_exception_source"] is None]
    applied_exceptions = [
        {
            "inst_id": inst_id,
            "scheduled_time_ms": r["scheduled_time_ms"],
            "scheduled_time_utc": ms_to_iso(r["scheduled_time_ms"]),
            "settlement_time_ms": r["settlement_time_ms"],
            "settlement_time_utc": ms_to_iso(r["settlement_time_ms"]),
            "realized_rate": format_decimal(r["realized_rate"]),
            "source": r["schedule_exception_source"],
            "outage_budget_ms": 0,
        }
        for r in in_window_rows
        if r["schedule_exception_source"] is not None
    ]
    in_window_off_schedule = [
        o for o in off_schedule_settlements if window_start_ms <= o["settlement_time_ms"] < window_end_ms
    ]
    in_window_conflicts = [c for c in conflicts if window_start_ms <= c["scheduled_time_ms"] < window_end_ms]
    in_window_defects = [
        d
        for d in defects
        if d.get("funding_time_ms") is None or window_start_ms <= d["funding_time_ms"] < window_end_ms
    ]

    before_candidates = [r for r in normalized_rows if r["scheduled_time_ms"] < window_start_ms]
    after_candidates = [r for r in normalized_rows if r["scheduled_time_ms"] >= window_end_ms]

    def _edge_summary(row: dict | None) -> dict | None:
        if row is None:
            return None
        return {
            "scheduled_time_ms": row["scheduled_time_ms"],
            "settlement_time_ms": row["settlement_time_ms"],
            "realized_rate": format_decimal(row["realized_rate"]),
            "sources": row["sources"],
        }

    valid = (
        not missing_settlements
        and not conflicts
        and not in_window_off_schedule
        and not in_window_defects
    )

    return {
        "inst_id": inst_id,
        "as_of_ms": as_of_ms,
        "retention_cutoff_ms": cutoff_ms,
        "window_start_ms": window_start_ms,
        "window_end_ms": window_end_ms,
        "schedule_rules": [
            {
                "effective_from_ms": r.effective_from_ms,
                "interval_hours": r.interval_hours,
                "source": r.source,
            }
            for r in rules
        ],
        "rows": normalized_rows,
        "expected_count": len(expected_slots),
        "observed_in_window_count": len(in_window_rows),
        "jittered_in_window_count": sum(1 for r in non_exception_in_window if r["execution_offset_ms"] > 0),
        "max_execution_offset_ms": max((r["execution_offset_ms"] for r in non_exception_in_window), default=0),
        "applied_schedule_exceptions": applied_exceptions,
        "missing_settlements": missing_settlements,
        "off_schedule_settlements": off_schedule_settlements,
        "conflicts": conflicts,
        "defects": defects,
        "unbacked_extra_rest": unbacked_extra_rest,
        "overlap": {
            "compared_count": compared_count,
            "agreed_count": agreed_count,
            "within_retention_agreed_count": within_retention_agreed,
            "extra_retention_agreed_count": extra_retention_agreed,
            "conflict_count": conflict_count,
            "sign_mismatch_count": sign_mismatch_count,
        },
        "boundary_evidence": {
            "first_expected_ms": expected_slots[0] if expected_slots else None,
            "last_expected_ms": expected_slots[-1] if expected_slots else None,
            "first_observed_in_window_ms": in_window_rows[0]["scheduled_time_ms"] if in_window_rows else None,
            "last_observed_in_window_ms": in_window_rows[-1]["scheduled_time_ms"] if in_window_rows else None,
            "adjacent_before": _edge_summary(before_candidates[-1] if before_candidates else None),
            "adjacent_after": _edge_summary(after_candidates[0] if after_candidates else None),
        },
        "valid": valid,
    }


def fetch_rest_funding(
    client: httpx.Client,
    inst_id: str,
    as_of_ms: int,
    sleep=time.sleep,
) -> dict:
    cursor = as_of_ms
    pages: list[dict] = []
    raw_pages: list[dict] = []
    all_rows: list[dict] = []
    all_defects: list[dict] = []
    oldest: int | None = None

    while True:
        params = {"instId": inst_id, "limit": "400", "after": str(cursor)}
        page, response = read_public(client, FUNDING, params, sleep)
        raw_body = response.content if response is not None else b""
        sha256 = hashlib.sha256(raw_body).hexdigest() if raw_body else None
        data = page.pop("data", None)
        page_index = len(pages)
        source = f"rest:{inst_id}:page-{page_index}#{sha256 or 'none'}"

        if "error" in page or data is None:
            pages.append({**page, "count": 0, "oldest": None, "newest": None, "sha256": sha256})
            termination = "inconclusive"
            break

        raw_pages.append({"index": page_index, "params": params, "at": page["at"], "sha256": sha256, "data": data})
        valid, defects = parse_rest_funding_rows(data, inst_id, source=source)
        all_rows.extend(valid)
        all_defects.extend(defects)

        stamps = [r["funding_time_ms"] for r in valid]
        for d in defects:
            if d.get("funding_time_ms") is not None:
                stamps.append(d["funding_time_ms"])
        page_oldest = min(stamps, default=None)
        page_newest = max(stamps, default=None)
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
        cursor = page_oldest

    return {
        "inst_id": inst_id,
        "as_of_ms": as_of_ms,
        "termination": termination,
        "oldest": oldest,
        "newest": pages[0]["newest"] if pages else None,
        "pages": pages,
        "raw_pages": raw_pages,
        "rows": all_rows,
        "defects": all_defects,
    }


def download_archive_bytes(
    client: httpx.Client,
    url: str,
    sleep=time.sleep,
) -> dict:
    entry = {"url": url, "at": datetime.now(UTC).isoformat()}
    failures: list[str] = []
    response: httpx.Response | None = None
    for attempt in range(1, 4):
        response = None
        entry.update(attempts=attempt, status=None)
        try:
            response = client.get(url, headers={"x-simulated-trading": "0"})
            entry["status"] = response.status_code
            response.raise_for_status()
            content = response.content
            return {
                **entry,
                "sha256": hashlib.sha256(content).hexdigest(),
                "size_bytes": len(content),
                "content": content,
                "failures": failures,
            }
        except httpx.HTTPStatusError as exc:
            error = str(exc)
            retry = response is not None and (
                response.status_code in {408, 429} or 500 <= response.status_code < 600
            )
        except httpx.TransportError as exc:
            error, retry = str(exc), True
        failures.append(error)
        if not retry or attempt == 3:
            return {**entry, "error": error, "failures": failures}
        sleep(2 ** (attempt - 1))
    return {**entry, "error": "exhausted", "failures": failures}


def _deduplicated_funding_files(discovery_doc: dict, inst_id: str) -> list[dict]:
    by_name: dict[str, dict] = {}
    for listing in discovery_doc["instruments"][inst_id]["archives"]:
        if listing["params"].get("module") != "3":
            continue
        for item in listing.get("files", []):
            by_name.setdefault(item["filename"], item)
    return [by_name[name] for name in sorted(by_name)]


def acquire_or_load_funding_store(
    *,
    store: Path,
    discovery_path: Path | None,
    offline: bool,
) -> dict:
    manifest_path = store / "manifest.json"
    if offline:
        if not manifest_path.exists():
            raise FileNotFoundError(f"Offline funding store manifest not found: {manifest_path}")
        return json.loads(manifest_path.read_bytes())

    if discovery_path is None:
        raise ValueError("--discovery is required when acquiring funding inputs")
    discovery_doc = json.loads(discovery_path.read_bytes())
    as_of_ms = int(time.time() * 1000)
    store.mkdir(parents=True, exist_ok=True)

    existing = json.loads(manifest_path.read_bytes()) if manifest_path.exists() else None
    manifest_instruments: dict[str, dict] = {}

    with PublicAPI(flag="0") as okx_client, httpx.Client(timeout=30.0, follow_redirects=True) as cdn_client:
        for inst_id in INSTRUMENTS:
            inst_dir = store / inst_id
            arch_dir = inst_dir / "archives"
            arch_dir.mkdir(parents=True, exist_ok=True)

            rest_bundle = fetch_rest_funding(okx_client, inst_id, as_of_ms)
            if rest_bundle["termination"] != "empty":
                raise ValueError(f"{inst_id} REST funding pagination terminated as {rest_bundle['termination']}")
            rest_file = inst_dir / "rest_pages.json"
            rest_bytes = (json.dumps(rest_bundle["raw_pages"], indent=2) + "\n").encode("utf-8")
            rest_file.write_bytes(rest_bytes)

            prev_files = (
                {f["filename"]: f for f in existing["instruments"].get(inst_id, {}).get("archives", [])}
                if existing
                else {}
            )
            archive_entries: list[dict] = []
            for item in _deduplicated_funding_files(discovery_doc, inst_id):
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
                "rest": {
                    "path": rest_file.relative_to(store).as_posix(),
                    "sha256": hashlib.sha256(rest_bytes).hexdigest(),
                    "termination": rest_bundle["termination"],
                    "oldest": rest_bundle["oldest"],
                    "newest": rest_bundle["newest"],
                    "pages": rest_bundle["pages"],
                },
                "archives": archive_entries,
            }

    manifest = {
        "schema_version": 1,
        "as_of_ms": existing["as_of_ms"] if existing and "as_of_ms" in existing else as_of_ms,
        "updated_at": datetime.now(UTC).isoformat(),
        "discovery_source": discovery_path.as_posix(),
        "instruments": manifest_instruments,
    }
    # Update as_of_ms to reflect the fresh REST capture instant.
    manifest["as_of_ms"] = as_of_ms
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def build_funding_review_report(store: Path, manifest: dict, window_start_ms: int) -> dict:
    as_of_ms = int(manifest["as_of_ms"])
    latest_closed_hour_ms = (as_of_ms // HOUR) * HOUR
    early_months = ("2021-09", "2021-10", "2021-11", "2021-12", "2022-01", "2022-02", "2022-03")
    post_outage_start_ms = iso_to_ms("2022-12-19T00:00:00+00:00")

    instruments_report: dict[str, dict] = {}
    for inst_id in INSTRUMENTS:
        inst_meta = manifest["instruments"][inst_id]
        rest_path = store / inst_meta["rest"]["path"]
        rest_bytes = rest_path.read_bytes()
        if hashlib.sha256(rest_bytes).hexdigest() != inst_meta["rest"]["sha256"]:
            raise ValueError(f"Checksum mismatch for {rest_path}")
        raw_pages = json.loads(rest_bytes)
        rest_rows: list[dict] = []
        defects: list[dict] = []
        for page in raw_pages:
            src = f"rest:{inst_id}:page-{page['index']}#{page['sha256']}"
            valid, page_defects = parse_rest_funding_rows(page["data"], inst_id, source=src)
            rest_rows.extend(valid)
            defects.extend(page_defects)

        archive_rows: list[dict] = []
        by_ym: dict[str, dict] = {}
        for arch_meta in inst_meta["archives"]:
            zpath = store / arch_meta["path"]
            zbytes = zpath.read_bytes()
            if hashlib.sha256(zbytes).hexdigest() != arch_meta["sha256"]:
                raise ValueError(f"Checksum mismatch for {zpath}")
            src = f"archive:{arch_meta['filename']}#{arch_meta['sha256']}"
            parsed = parse_archive_funding_zip(zbytes, inst_id, source=src)
            archive_rows.extend(parsed["rows"])
            defects.extend(parsed["defects"])
            ym = arch_meta["filename"].removeprefix(f"{inst_id}-fundingrates-").removesuffix(".zip")
            stamps = sorted(r["funding_time_ms"] for r in parsed["rows"])
            file_slots = [
                match_schedule_slot(
                    ts, list(DEFAULT_SCHEDULE), DEFAULT_MAX_JITTER_MS, validate_schedule_exceptions(DEFAULT_SCHEDULE_EXCEPTIONS, inst_id)
                )[0]
                for ts in stamps
            ]
            valid_slots = {s for s in file_slots if s is not None}
            span_expected = (
                expected_schedule_slots(min(valid_slots), max(valid_slots) + 1, list(DEFAULT_SCHEDULE))
                if valid_slots
                else []
            )
            span_missing = [ms_to_iso(s) for s in span_expected if s not in valid_slots]
            by_ym[ym] = {
                "present": True,
                "filename": arch_meta["filename"],
                "sha256": arch_meta["sha256"],
                "matched_count": parsed["matched_count"],
                "other_instrument_count": parsed["other_instrument_count"],
                "defect_count": len(parsed["defects"]),
                "oldest_ms": stamps[0] if stamps else None,
                "oldest_utc": ms_to_iso(stamps[0] if stamps else None),
                "newest_ms": stamps[-1] if stamps else None,
                "newest_utc": ms_to_iso(stamps[-1] if stamps else None),
                "missing_within_file_span_utc": span_missing,
            }

        early_audit = {
            ym: by_ym.get(ym, {"present": False, "matched_count": 0})
            for ym in early_months
        }

        feb25_start_ms = iso_to_ms("2022-02-25T16:00:00+00:00")
        feb25_eval = reconcile_funding(
            inst_id=inst_id,
            archive_rows=archive_rows,
            rest_rows=rest_rows,
            as_of_ms=as_of_ms,
            window_start_ms=feb25_start_ms,
            window_end_ms=latest_closed_hour_ms,
            parse_defects=defects,
        )
        march_eval = reconcile_funding(
            inst_id=inst_id,
            archive_rows=archive_rows,
            rest_rows=rest_rows,
            as_of_ms=as_of_ms,
            window_start_ms=window_start_ms,
            window_end_ms=latest_closed_hour_ms,
            parse_defects=defects,
        )
        post_dec_2022_eval = reconcile_funding(
            inst_id=inst_id,
            archive_rows=archive_rows,
            rest_rows=rest_rows,
            as_of_ms=as_of_ms,
            window_start_ms=post_outage_start_ms,
            window_end_ms=latest_closed_hour_ms,
            parse_defects=defects,
        )

        all_rows = march_eval["rows"]
        pos_count = sum(1 for r in all_rows if r["realized_rate"] > 0)
        neg_count = sum(1 for r in all_rows if r["realized_rate"] < 0)
        zero_count = sum(1 for r in all_rows if r["realized_rate"] == 0)

        instruments_report[inst_id] = {
            "archive_file_count": len(inst_meta["archives"]),
            "archive_row_count": len(archive_rows),
            "rest_row_count": len(rest_rows),
            "normalized_row_count": len(all_rows),
            "rate_signs": {"positive": pos_count, "negative": neg_count, "zero": zero_count},
            "retention_cutoff_ms": march_eval["retention_cutoff_ms"],
            "retention_cutoff_utc": ms_to_iso(march_eval["retention_cutoff_ms"]),
            "rest_bounds_utc": {
                "oldest": ms_to_iso(inst_meta["rest"]["oldest"]),
                "newest": ms_to_iso(inst_meta["rest"]["newest"]),
            },
            "early_files_audit": early_audit,
            "overlap": march_eval["overlap"],
            "unbacked_extra_rest_count": len(march_eval["unbacked_extra_rest"]),
            "conflicts": march_eval["conflicts"],
            "defects": march_eval["defects"],
            "off_schedule_settlements": [
                {**o, "settlement_time_utc": ms_to_iso(o["settlement_time_ms"])}
                for o in march_eval["off_schedule_settlements"]
            ],
            "from_2022_02_25T16Z": {
                "window_start_utc": ms_to_iso(feb25_start_ms),
                "window_end_utc": ms_to_iso(latest_closed_hour_ms),
                "expected_count": feb25_eval["expected_count"],
                "observed_in_window_count": feb25_eval["observed_in_window_count"],
                "applied_schedule_exceptions": feb25_eval["applied_schedule_exceptions"],
                "missing_settlements_utc": [ms_to_iso(t) for t in feb25_eval["missing_settlements"]],
                "valid": feb25_eval["valid"],
            },
            "from_window_start": {
                "window_start_utc": ms_to_iso(window_start_ms),
                "window_end_utc": ms_to_iso(latest_closed_hour_ms),
                "expected_count": march_eval["expected_count"],
                "observed_in_window_count": march_eval["observed_in_window_count"],
                "jittered_in_window_count": march_eval["jittered_in_window_count"],
                "max_execution_offset_ms": march_eval["max_execution_offset_ms"],
                "applied_schedule_exceptions": march_eval["applied_schedule_exceptions"],
                "missing_settlements_utc": [ms_to_iso(t) for t in march_eval["missing_settlements"]],
                "boundary_evidence": march_eval["boundary_evidence"],
                "valid": march_eval["valid"],
            },
            "from_2022_12_19": {
                "window_start_utc": ms_to_iso(post_outage_start_ms),
                "window_end_utc": ms_to_iso(latest_closed_hour_ms),
                "expected_count": post_dec_2022_eval["expected_count"],
                "observed_in_window_count": post_dec_2022_eval["observed_in_window_count"],
                "jittered_in_window_count": post_dec_2022_eval["jittered_in_window_count"],
                "max_execution_offset_ms": post_dec_2022_eval["max_execution_offset_ms"],
                "missing_settlements_utc": [ms_to_iso(t) for t in post_dec_2022_eval["missing_settlements"]],
                "valid": post_dec_2022_eval["valid"],
            },
        }

    return {
        "schema_version": 1,
        "as_of_ms": as_of_ms,
        "as_of_utc": ms_to_iso(as_of_ms),
        "latest_closed_hour_utc": ms_to_iso(latest_closed_hour_ms),
        "store": store.as_posix(),
        "instruments": instruments_report,
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--discovery", type=Path, help="Path to discovery-review.json")
    parser.add_argument("--store", required=True, type=Path, help="Directory for cached funding inputs")
    parser.add_argument("--report", required=True, type=Path, help="Output JSON report path")
    parser.add_argument(
        "--window-start",
        default="2022-03-01T00:00:00+00:00",
        help="Candidate UTC window start ISO-8601 timestamp",
    )
    parser.add_argument("--offline", action="store_true", help="Reproduce strictly from --store without network")
    args = parser.parse_args(argv)

    manifest = acquire_or_load_funding_store(
        store=args.store,
        discovery_path=args.discovery,
        offline=args.offline,
    )
    report = build_funding_review_report(args.store, manifest, iso_to_ms(args.window_start))
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote funding review report to {args.report}")


if __name__ == "__main__":
    main()
