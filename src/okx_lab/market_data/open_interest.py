"""Normalize OKX hourly open interest and determine Stage 1 feature eligibility."""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import httpx
from okx.PublicData import PublicAPI

from .candles import _contract_sizes_from_manifest, parse_candle_decimal
from .discovery import CATALOG, HOUR, OI
from .funding import format_decimal, iso_to_ms, ms_to_iso
from .instruments import INSTRUMENTS
from .sources import read_public


def parse_rest_oi_rows(
    rows: list[list[str]],
    inst_id: str,
    source: str,
    contract_size: Decimal | None = None,
) -> dict:
    valid: list[dict] = []
    defects: list[dict] = []

    for row in rows:
        if not isinstance(row, list) or len(row) < 4:
            defects.append(
                {"inst_id": inst_id, "observation_time_ms": None, "reason": "invalid_row", "source": source}
            )
            continue
        try:
            obs_ms = int(row[0])
        except (TypeError, ValueError):
            defects.append(
                {"inst_id": inst_id, "observation_time_ms": None, "reason": "invalid_timestamp", "source": source}
            )
            continue
        if obs_ms % HOUR != 0:
            defects.append(
                {
                    "inst_id": inst_id,
                    "observation_time_ms": obs_ms,
                    "reason": "off_grid_timestamp",
                    "source": source,
                }
            )
            continue
        try:
            oi_contracts = parse_candle_decimal(row[1])
            oi_ccy = parse_candle_decimal(row[2]) if row[2] and row[2] != "None" else None
        except ValueError:
            defects.append(
                {"inst_id": inst_id, "observation_time_ms": obs_ms, "reason": "invalid_numeric", "source": source}
            )
            continue

        if oi_contracts < 0:
            defects.append(
                {
                    "inst_id": inst_id,
                    "observation_time_ms": obs_ms,
                    "reason": "negative_open_interest",
                    "source": source,
                }
            )
            continue

        if contract_size is not None and oi_ccy is not None and oi_contracts > 0:
            expected_ccy = oi_contracts * contract_size
            if abs(oi_ccy - expected_ccy) > Decimal("0.01") * expected_ccy:
                defects.append(
                    {
                        "inst_id": inst_id,
                        "observation_time_ms": obs_ms,
                        "oi_contracts": format_decimal(oi_contracts),
                        "oi_ccy": format_decimal(oi_ccy),
                        "expected_oi_ccy": format_decimal(expected_ccy),
                        "reason": "contract_unit_mismatch",
                        "source": source,
                    }
                )
                continue

        valid.append(
            {
                "inst_id": inst_id,
                "observation_time_ms": obs_ms,
                "available_from_ms": obs_ms,
                "source_interval": "1H",
                "oi_contracts": oi_contracts,
                "source": source,
            }
        )

    return {"rows": valid, "defects": defects}


def evaluate_oi_eligibility(
    *,
    rows_by_instrument: dict[str, list[dict]],
    window_start_ms: int,
    window_end_ms: int,
    archive_status: dict[str, dict] | None = None,
    defects_by_instrument: dict[str, list[dict]] | None = None,
) -> dict:
    if window_start_ms % HOUR != 0 or window_end_ms % HOUR != 0 or window_end_ms < window_start_ms:
        raise ValueError("OI evaluation window must lie on the UTC hour grid with end >= start")

    expected_count = (window_end_ms - window_start_ms) // HOUR
    per_inst: dict[str, dict] = {}
    ineligible_reasons: list[str] = []

    for inst_id in INSTRUMENTS:
        raw_rows = rows_by_instrument.get(inst_id, [])
        defects = list((defects_by_instrument or {}).get(inst_id, []))
        arch_info = (archive_status or {}).get(
            inst_id,
            {"supported": False, "reason": "no_published_oi_archive_module"},
        )

        by_time: dict[int, list[dict]] = {}
        for row in raw_rows:
            by_time.setdefault(row["observation_time_ms"], []).append(row)

        normalized: dict[int, dict] = {}
        conflicts: list[dict] = []
        for ts_ms in sorted(by_time):
            group = by_time[ts_ms]
            distinct = {g["oi_contracts"] for g in group}
            if len(distinct) > 1:
                conflicts.append(
                    {
                        "inst_id": inst_id,
                        "observation_time_ms": ts_ms,
                        "values": [format_decimal(v) for v in sorted(distinct)],
                        "sources": sorted({g["source"] for g in group}),
                    }
                )
                continue
            normalized[ts_ms] = {
                "inst_id": inst_id,
                "observation_time_ms": ts_ms,
                "available_from_ms": ts_ms,
                "source_interval": "1H",
                "oi_contracts": group[0]["oi_contracts"],
                "sources": sorted({g["source"] for g in group}),
            }

        all_times = sorted(normalized)
        in_window_times = [ts for ts in all_times if window_start_ms <= ts < window_end_ms]
        missing = [ts for ts in range(window_start_ms, window_end_ms, HOUR) if ts not in normalized]
        in_window_defects = [
            d
            for d in defects
            if d.get("observation_time_ms") is None or window_start_ms <= d["observation_time_ms"] < window_end_ms
        ]

        eligible = not missing and not conflicts and not in_window_defects
        if eligible:
            reason = "validated_full_window_coverage"
        elif missing:
            reason = (
                f"REST retention covers {len(in_window_times)}/{expected_count} hours and official catalog "
                f"cannot backfill ({arch_info.get('reason', 'unsupported')})"
            )
            ineligible_reasons.append(f"{inst_id}: {reason}")
        elif conflicts:
            reason = "conflicting_oi_observations"
            ineligible_reasons.append(f"{inst_id}: {reason}")
        else:
            reason = "oi_parse_defects"
            ineligible_reasons.append(f"{inst_id}: {reason}")

        per_inst[inst_id] = {
            "eligible": eligible,
            "reason": reason,
            "source_interval": "1H",
            "feature_availability_rule": "observation_time_ms (point-in-time at bar open >= observation_time_ms)",
            "expected_count": expected_count,
            "observed_in_window_count": len(in_window_times),
            "missing_in_window_count": len(missing),
            "coverage_ratio": round(len(in_window_times) / expected_count, 6) if expected_count else 1.0,
            "oldest_observed_ms": all_times[0] if all_times else None,
            "oldest_observed_utc": ms_to_iso(all_times[0] if all_times else None),
            "newest_observed_ms": all_times[-1] if all_times else None,
            "newest_observed_utc": ms_to_iso(all_times[-1] if all_times else None),
            "uncovered_start_ms": missing[0] if missing else None,
            "uncovered_start_utc": ms_to_iso(missing[0] if missing else None),
            "uncovered_end_ms": (missing[-1] + HOUR) if missing else None,
            "uncovered_end_utc": ms_to_iso((missing[-1] + HOUR) if missing else None),
            "archive_catalog": arch_info,
            "conflict_count": len(conflicts),
            "defect_count": len(in_window_defects),
        }

    overall_eligible = all(per_inst[inst]["eligible"] for inst in INSTRUMENTS)
    return {
        "oi_feature_eligible": overall_eligible,
        "reason": "validated_full_window_coverage" if overall_eligible else "; ".join(ineligible_reasons),
        "common_window_start_ms": window_start_ms,
        "common_window_end_ms": window_end_ms,
        "common_window_start_utc": ms_to_iso(window_start_ms),
        "common_window_end_utc": ms_to_iso(window_end_ms),
        "instruments": per_inst,
    }


def fetch_rest_open_interest(
    client: httpx.Client,
    inst_id: str,
    *,
    as_of_ms: int,
    contract_size: Decimal | None = None,
    sleep=time.sleep,
) -> dict:
    cursor = as_of_ms
    pages: list[dict] = []
    raw_pages: list[dict] = []
    all_rows: list[dict] = []
    all_defects: list[dict] = []
    oldest: int | None = None

    while True:
        params = {"instId": inst_id, "period": "1H", "limit": "100", "end": str(cursor)}
        page, response = read_public(client, OI, params, sleep)
        raw_body = response.content if response is not None else b""
        sha256 = hashlib.sha256(raw_body).hexdigest() if raw_body else None
        data = page.pop("data", None)
        page_index = len(pages)
        source = f"rest:{inst_id}:oi:page-{page_index}#{sha256 or 'none'}"

        if "error" in page or data is None:
            pages.append({**page, "count": 0, "oldest": None, "newest": None, "sha256": sha256})
            termination = "inconclusive"
            break

        raw_pages.append({"index": page_index, "params": params, "at": page["at"], "sha256": sha256, "data": data})
        parsed = parse_rest_oi_rows(data, inst_id, source, contract_size=contract_size)
        all_rows.extend(parsed["rows"])
        all_defects.extend(parsed["defects"])

        stamps = []
        for row in data:
            if isinstance(row, list) and row:
                try:
                    stamps.append(int(row[0]))
                except (TypeError, ValueError):
                    pass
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
        "page_count": len(pages),
        "pages": pages,
        "raw_pages": raw_pages,
        "rows": all_rows,
        "defects": all_defects,
    }


def probe_oi_archive_catalog(
    client: httpx.Client,
    inst_id: str,
    *,
    begin_ms: int,
    end_ms: int,
    sleep=time.sleep,
) -> dict:
    # OKX published modules are 1 (trades), 2 (1m candlesticks), 3 (funding), 6 (orderbook);
    # probe module="4" / check whether any OI archive exists.
    params = {
        "module": "4",
        "instType": "SWAP",
        "instFamilyList": inst_id.removesuffix("-SWAP"),
        "dateAggrType": "monthly",
        "begin": str(begin_ms),
        "end": str(end_ms),
    }
    page, _ = read_public(client, CATALOG, params, sleep)
    if "error" in page:
        return {
            "supported": False,
            "reason": f"no_published_oi_archive_module ({page['error']})",
            "probe": page,
        }
    files = [
        item["filename"]
        for group in page.get("data", [])
        for detail in group.get("details", [])
        for item in detail.get("groupDetails", [])
        if item.get("filename", "").startswith(inst_id + "-") and "oi" in item.get("filename", "").lower()
    ]
    return {
        "supported": bool(files),
        "reason": "found_oi_files" if files else "no_instrument_hourly_oi_archive_files",
        "files": files,
        "probe": {k: v for k, v in page.items() if k != "data"},
    }


def acquire_or_load_oi_store(*, store: Path, manifest_path: Path, offline: bool) -> dict:
    store_manifest = store / "manifest.json"
    if offline:
        if not store_manifest.exists():
            raise FileNotFoundError(f"Offline OI store manifest not found: {store_manifest}")
        return json.loads(store_manifest.read_bytes())

    contract_sizes = _contract_sizes_from_manifest(manifest_path)
    as_of_ms = int(time.time() * 1000)
    store.mkdir(parents=True, exist_ok=True)
    cat_begin = iso_to_ms("2026-09-01T00:00:00+00:00")
    cat_end = iso_to_ms("2026-11-30T23:59:59+00:00")
    instruments_meta: dict[str, dict] = {}

    with PublicAPI(flag="0") as client:
        for inst_id in INSTRUMENTS:
            inst_dir = store / inst_id
            inst_dir.mkdir(parents=True, exist_ok=True)
            c_size = contract_sizes[inst_id]

            bundle = fetch_rest_open_interest(client, inst_id, as_of_ms=as_of_ms, contract_size=c_size)
            if bundle["termination"] != "empty":
                raise ValueError(f"{inst_id} OI pagination terminated as {bundle['termination']}")
            rest_path = inst_dir / "rest_oi_pages.json"
            rest_bytes = (json.dumps(bundle["raw_pages"], indent=2) + "\n").encode("utf-8")
            rest_path.write_bytes(rest_bytes)

            cat_status = probe_oi_archive_catalog(client, inst_id, begin_ms=cat_begin, end_ms=cat_end)
            instruments_meta[inst_id] = {
                "contract_size": format_decimal(c_size),
                "rest": {
                    "path": rest_path.relative_to(store).as_posix(),
                    "sha256": hashlib.sha256(rest_bytes).hexdigest(),
                    "termination": bundle["termination"],
                    "page_count": bundle["page_count"],
                    "oldest": bundle["oldest"],
                    "newest": bundle["newest"],
                },
                "archive_catalog": cat_status,
            }

    doc = {
        "schema_version": 1,
        "as_of_ms": as_of_ms,
        "updated_at": datetime.now(UTC).isoformat(),
        "instrument_manifest": manifest_path.as_posix(),
        "instruments": instruments_meta,
    }
    store_manifest.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return doc


def build_oi_review_report(store: Path, store_manifest: dict, window_start_ms: int) -> dict:
    as_of_ms = int(store_manifest["as_of_ms"])
    latest_closed_hour_ms = (as_of_ms // HOUR) * HOUR

    rows_by_inst: dict[str, list[dict]] = {}
    defects_by_inst: dict[str, list[dict]] = {}
    arch_by_inst: dict[str, dict] = {}

    for inst_id in INSTRUMENTS:
        meta = store_manifest["instruments"][inst_id]
        c_size = Decimal(meta["contract_size"])
        rpath = store / meta["rest"]["path"]
        rbytes = rpath.read_bytes()
        if hashlib.sha256(rbytes).hexdigest() != meta["rest"]["sha256"]:
            raise ValueError(f"Checksum mismatch for {rpath}")

        rows: list[dict] = []
        defects: list[dict] = []
        for page in json.loads(rbytes):
            src = f"rest:{inst_id}:oi:page-{page['index']}#{page['sha256']}"
            parsed = parse_rest_oi_rows(page["data"], inst_id, src, contract_size=c_size)
            rows.extend(parsed["rows"])
            defects.extend(parsed["defects"])
        rows_by_inst[inst_id] = rows
        defects_by_inst[inst_id] = defects
        arch_by_inst[inst_id] = meta["archive_catalog"]

    eligibility = evaluate_oi_eligibility(
        rows_by_instrument=rows_by_inst,
        window_start_ms=window_start_ms,
        window_end_ms=latest_closed_hour_ms,
        archive_status=arch_by_inst,
        defects_by_instrument=defects_by_inst,
    )
    return {
        "schema_version": 1,
        "as_of_ms": as_of_ms,
        "as_of_utc": ms_to_iso(as_of_ms),
        "store": store.as_posix(),
        **eligibility,
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path, help="Task 1 instrument manifest.json")
    parser.add_argument("--store", required=True, type=Path, help="Directory for cached OI inputs")
    parser.add_argument("--report", required=True, type=Path, help="Output JSON report path")
    parser.add_argument("--window-start", default="2022-03-01T00:00:00+00:00")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args(argv)

    store_manifest = acquire_or_load_oi_store(
        store=args.store,
        manifest_path=args.manifest,
        offline=args.offline,
    )
    report = build_oi_review_report(args.store, store_manifest, iso_to_ms(args.window_start))
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote OI eligibility report to {args.report}")


if __name__ == "__main__":
    main()
