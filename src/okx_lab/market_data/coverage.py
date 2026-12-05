"""Offline Stage 0 verification of one immutable market-data snapshot."""

import calendar
import json
from collections import Counter
from dataclasses import fields
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pyarrow.parquet as pq

from .contract_changes import historical_terms
from .discovery import HOUR
from .funding import ScheduleRule, expected_schedule_slots, format_decimal, ms_to_iso
from .instruments import INSTRUMENTS, contract_terms
from .outages import OutageRecord, evaluate_outages
from .snapshot import canonical_json_sha256, validate_snapshot_id, verify_snapshot_file_hashes


def spans_three_years(start_ms: int, end_ms: int) -> bool:
    start = datetime.fromtimestamp(start_ms / 1000, UTC)
    year = start.year + 3
    anniversary = start.replace(year=year, day=min(start.day, calendar.monthrange(year, start.month)[1]))
    return end_ms >= int(anniversary.timestamp() * 1000)


def grid_summary(times, expected):
    counts = Counter(times)
    missing = sorted(expected.difference(counts))
    return {
        "expected": len(expected), "observed": len(times), "first_utc": ms_to_iso(min(times, default=None)),
        "last_utc": ms_to_iso(max(times, default=None)), "missing_ms": missing,
        "unexpected_ms": sorted(counts.keys() - expected),
        "duplicate_rows": len(times) - len(counts),
    }


def normalized_rows(directory, entry, name):
    rows = pq.read_table(directory / entry["path"]).to_pylist()
    by_inst = {inst: [] for inst in INSTRUMENTS}
    canonical = []
    for row in rows:
        item = {}
        for key, value in row.items():
            if isinstance(value, datetime):
                item[key + "_ms"] = round(value.timestamp() * 1000)
            elif isinstance(value, Decimal):
                item[key] = format_decimal(value)
            elif key != "schema_version":
                item[key] = value
        canonical.append(item)
        by_inst[item["inst_id"]].append(item)
    digest = entry[f"normalized_{name}_canonical_sha256"]
    if len(rows) != entry["row_count"] or canonical_json_sha256(canonical) != digest:
        raise ValueError(f"{name} normalized row count or canonical checksum mismatch")
    return by_inst


def source_ranges(rows, time_field, interval_ms):
    ranges = []
    for row in rows:
        timestamp = row[time_field]
        origin = row["primary_origin"]
        if ranges and ranges[-1]["origin"] == origin and timestamp == ranges[-1]["last_ms"] + interval_ms:
            ranges[-1]["last_ms"] = timestamp
            ranges[-1]["count"] += 1
        else:
            ranges.append({"origin": origin, "first_ms": timestamp, "last_ms": timestamp, "count": 1})
    return ranges


def check_snapshot(directory, manifest):
    verify_snapshot_file_hashes(directory, manifest)
    start, end = manifest["window_start_ms"], manifest["frozen_window_end_ms"]
    if start % HOUR or end != manifest["as_of_ms"] // HOUR * HOUR or start >= end:
        raise ValueError("Invalid frozen window")
    failures = [] if spans_three_years(start, end) else ["common window below three calendar years"]
    evidence = manifest["evidence"]
    def load(key):
        return json.loads((directory / evidence[key]["path"]).read_bytes())

    outage_list, mask, schedule = load("outages"), load("hourly_mask"), load("funding_schedule")
    if mask["window_start_ms"] != start or mask["window_end_ms"] != end:
        raise ValueError("Hourly mask window mismatch")
    notices, audit, discovery = load("contract_notices"), load("reconciliation"), load("discovery")
    digests = manifest["digests"]
    for obj, name in [(outage_list, "outage_list"), (schedule, "funding_schedule"), (notices, "contract_notices")]:
        if canonical_json_sha256(obj) != digests[name + "_canonical_sha256"]:
            raise ValueError(f"{name} canonical checksum mismatch")
    for key in ("outage_list_canonical_sha256", "outages_file_sha256"):
        if digests[key] != mask[key]:
            raise ValueError(f"Hourly mask {key} mismatch")
    if digests["outages_file_sha256"] != evidence["outages"]["file_sha256"]:
        raise ValueError("Outage list file checksum mismatch")
    for series, prefix in (("candles", "candles"), ("funding", "funding"), ("open_interest", "oi")):
        entry = manifest["series"][series]
        if (entry["file_sha256"] != digests[series + "_parquet_file_sha256"]
                or entry[f"normalized_{prefix}_canonical_sha256"] != digests[f"normalized_{prefix}_canonical_sha256"]):
            raise ValueError(f"{series} manifest checksum mismatch")
    records = [OutageRecord(**{f.name: r[f.name] for f in fields(OutageRecord)}) for r in outage_list["entries"]]
    hours = set(range(start, end, HOUR))
    slots = set(expected_schedule_slots(start, end, [ScheduleRule(**r) for r in schedule["rules"]]))
    candles = normalized_rows(directory, manifest["series"]["candles"], "candles")
    funding = normalized_rows(directory, manifest["series"]["funding"], "funding")
    oi = normalized_rows(directory, manifest["series"]["open_interest"], "oi")
    instruments, minute_gaps, funding_gaps = {}, {}, {}
    eligible = True
    for inst in INSTRUMENTS:
        meta = manifest["instruments"][inst]
        if contract_terms(json.loads((directory / meta["path"]).read_bytes()), inst) != meta["terms"]:
            failures.append(f"{inst}: snapshot contract terms disagree with raw response")
        c = grid_summary([r["open_time_ms"] for r in candles[inst]], hours)
        f = grid_summary([r["scheduled_time_ms"] for r in funding[inst]], slots)
        o = grid_summary([r["observation_time_ms"] for r in oi[inst]], hours)
        o["missing_count"] = len(o.pop("missing_ms"))
        eligible &= not (o["missing_count"] or o["unexpected_ms"] or o["duplicate_rows"] or audit[inst]["oi_defects"])
        minute_gaps[inst] = [(t, t + HOUR) for t in c["missing_ms"]]
        funding_gaps[inst] = f["missing_ms"]
        c["sources"] = source_ranges(candles[inst], "open_time_ms", HOUR)
        f["sources"] = source_ranges(funding[inst], "scheduled_time_ms", 8 * HOUR)
        masked = set(mask["masked_hours_utc"][inst])
        if any(r["is_masked"] != (ms_to_iso(r["open_time_ms"]) in masked) for r in candles[inst]):
            failures.append(f"{inst}: Parquet outage flags disagree")
        for series, counts in [("candles", c), ("funding", f)]:
            review = audit[inst][series]
            if counts["unexpected_ms"] or counts["duplicate_rows"] or review["observed_in_window_count"] != counts["observed"]:
                failures.append(f"{inst}: {series} unexpected keys, duplicates or count mismatch")
            # Documented interruptions may excuse missing slots only. All other validation still applies.
            if series == "candles":
                defects = [d for d in review["rest_defects"] if d.get("open_time_ms") is None or start <= d["open_time_ms"] < end]
                if review["conflict_hours"] or defects or review["overlap"]["archive_minute_conflict_count"]:
                    failures.append(f"{inst}: candle reconciliation defects")
            elif not review["valid"]:
                if not f["missing_ms"] or any(review[k] for k in ("off_schedule_settlements","conflicts","defects","unbacked_extra_rest")):
                    failures.append(f"{inst}: funding reconciliation defects")
        if any(not row["source_refs"] for row in candles[inst] + funding[inst]):
            failures.append(f"{inst}: missing required-series provenance")
        instrument_sources = discovery["instruments"][inst]
        instruments[inst] = {"candles": c, "funding": f, "oi": o,
                             "reconciliation": audit[inst],
                             "source_bounds": {k: {v: instrument_sources[k].get(v) for v in ("oldest","newest","termination","boundary")}
                                               for k in ("candles","funding","oi")},
                             "archive_files": {k: len(manifest["raw"][inst][k]) for k in ("candle_archives","funding_archives")}}
    outage_report = evaluate_outages(outages=records, window_start_ms=start, window_end_ms=end,
                                     required_minute_gaps=minute_gaps, missing_funding_settlements=funding_gaps,
                                     outages_file_sha256=digests["outages_file_sha256"])
    for inst in INSTRUMENTS:
        if mask["masked_hours_utc"][inst] != outage_report["instruments"][inst]["masked_hours_utc"]:
            failures.append(f"{inst}: hourly mask differs from evidenced intervals")
    failures.extend(outage_report["failure_reasons"])
    terms = historical_terms([directory / "manifest.json"], notices, ms_to_iso(start))
    return {"verdict": "FAIL" if failures else "PASS", "failure_reasons": failures,
            "as_of_utc": manifest["as_of_utc"], "window_start_utc": ms_to_iso(start),
            "window_end_utc": ms_to_iso(end), "window_start_rationale": manifest["window_start_rationale"],
            "instruments": instruments, "oi_feature_eligible": eligible, "outages": outage_report,
            "contract_terms_at_start": terms,
            "contract_unit_basis": "Native swap candle volumes are reported in contracts. "
                                   "Historical auxiliary base-volume comparisons are recorded in reconciliation.",
            "digests": digests}


def verify(store: Path, snapshot_id: str, report_path: Path) -> bool:
    validate_snapshot_id(snapshot_id)
    directory = store / "snapshots" / snapshot_id
    if report_path.resolve().is_relative_to(directory.resolve()):
        raise ValueError("Write coverage reports outside the frozen snapshot")
    try:
        manifest = json.loads((directory / "manifest.json").read_bytes())
        if manifest["snapshot_id"] != snapshot_id:
            raise ValueError("Snapshot identity mismatch")
        report = check_snapshot(directory, manifest)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        report = {"verdict": "FAIL", "failure_reasons": [str(exc)]}
    report["snapshot_id"] = snapshot_id
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_bytes((json.dumps(report, indent=2, sort_keys=True) + "\n").encode())
    return report["verdict"] == "PASS"
