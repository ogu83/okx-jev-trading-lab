"""Assemble a named, checksum-verified, resumable Stage 0 OKX market-data snapshot."""

from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import UTC, datetime
from decimal import Decimal
from functools import partial
from pathlib import Path, PureWindowsPath
from typing import Iterable

import httpx
import pyarrow as pa
import pyarrow.parquet as pq
from okx.PublicData import PublicAPI

from .candles import (
    MINUTE,
    _deduplicated_candle_archives,
    derive_archive_hours,
    fetch_rest_candles,
    parse_archive_minute_zip,
    parse_rest_candle_rows,
    reconcile_candles,
)
from .discovery import HOUR, get_page, inventory
from .funding import (
    DEFAULT_SCHEDULE,
    DEFAULT_SCHEDULE_EXCEPTIONS,
    ScheduleException,
    ScheduleRule,
    _deduplicated_funding_files,
    download_archive_bytes,
    fetch_rest_funding,
    format_decimal,
    iso_to_ms,
    ms_to_iso,
    parse_archive_funding_zip,
    parse_rest_funding_rows,
    reconcile_funding,
)
from .instruments import INSTRUMENTS, contract_terms
from .open_interest import fetch_rest_open_interest, parse_rest_oi_rows, probe_oi_archive_catalog
from .outages import (
    DEFAULT_OUTAGES,
    OUTAGE_SCHEMA_VERSION,
    OutageRecord,
    evaluate_outages,
    outage_list_canonical_digest,
    serialize_outage_list,
)
from .sources import read_public

SNAPSHOT_SCHEMA_VERSION = 2
PARQUET_SCHEMA_VERSION = 1
APPROVED_WINDOW_START_MS = 1646092800000  # 2022-03-01T00:00:00+00:00

CANDLES_PARQUET_SCHEMA = pa.schema(
    [
        ("inst_id", pa.string()),
        ("open_time", pa.timestamp("ms", tz="UTC")),
        ("close_time", pa.timestamp("ms", tz="UTC")),
        ("open", pa.decimal128(38, 18)),
        ("high", pa.decimal128(38, 18)),
        ("low", pa.decimal128(38, 18)),
        ("close", pa.decimal128(38, 18)),
        ("volume_contracts", pa.decimal128(38, 18)),
        ("is_masked", pa.bool_()),
        ("overlap_verified", pa.bool_()),
        ("primary_origin", pa.string()),
        ("source_refs", pa.list_(pa.string())),
        ("schema_version", pa.int32()),
    ]
)

FUNDING_PARQUET_SCHEMA = pa.schema(
    [
        ("inst_id", pa.string()),
        ("scheduled_time", pa.timestamp("ms", tz="UTC")),
        ("settlement_time", pa.timestamp("ms", tz="UTC")),
        ("realized_rate", pa.decimal128(38, 18)),
        ("overlap_verified", pa.bool_()),
        ("primary_origin", pa.string()),
        ("schedule_exception_source", pa.string()),
        ("source_refs", pa.list_(pa.string())),
        ("schema_version", pa.int32()),
    ]
)

OI_PARQUET_SCHEMA = pa.schema(
    [
        ("inst_id", pa.string()),
        ("observation_time", pa.timestamp("ms", tz="UTC")),
        ("available_from", pa.timestamp("ms", tz="UTC")),
        ("source_interval", pa.string()),
        ("oi_contracts", pa.decimal128(38, 18)),
        ("source_refs", pa.list_(pa.string())),
        ("schema_version", pa.int32()),
    ]
)


def validate_snapshot_id(snapshot_id: str) -> None:
    if (
        not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", snapshot_id)
        or snapshot_id.endswith(".")
        or PureWindowsPath(snapshot_id).is_reserved()
    ):
        raise ValueError(f"Invalid snapshot ID: {snapshot_id!r}")


def canonical_json_sha256(obj: object) -> str:
    payload = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _scale_18(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.000000000000000001"))


def _write_state(staging: Path, state: dict) -> None:
    tmp = staging / "state.json.tmp"
    tmp.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    tmp.replace(staging / "state.json")


def _file_valid(staging: Path, meta: dict | None) -> bool:
    if not meta or "path" not in meta or "file_sha256" not in meta:
        return False
    target = staging / meta["path"]
    if not target.is_file():
        return False
    return hashlib.sha256(target.read_bytes()).hexdigest() == meta["file_sha256"]


def _contract_size_from_terms(terms: dict[str, str]) -> Decimal:
    ct_val = Decimal(terms["ctVal"])
    ct_mult = Decimal(terms["ctMult"] or "1")
    return ct_val * ct_mult


def _write_candles_parquet(path: Path, rows_by_inst: dict[str, list[dict]], masked_by_inst: dict[str, set[int]]) -> str:
    ordered: list[dict] = []
    canonical_rows: list[dict] = []
    for inst_id in sorted(rows_by_inst):
        masked = masked_by_inst.get(inst_id, set())
        for r in sorted(rows_by_inst[inst_id], key=lambda item: item["open_time_ms"]):
            is_masked = r["open_time_ms"] in masked
            ordered.append(
                {
                    "inst_id": inst_id,
                    "open_time": datetime.fromtimestamp(r["open_time_ms"] / 1000, UTC),
                    "close_time": datetime.fromtimestamp(r["close_time_ms"] / 1000, UTC),
                    "open": _scale_18(r["open"]),
                    "high": _scale_18(r["high"]),
                    "low": _scale_18(r["low"]),
                    "close": _scale_18(r["close"]),
                    "volume_contracts": _scale_18(r["volume_contracts"]),
                    "is_masked": is_masked,
                    "overlap_verified": r["overlap_verified"],
                    "primary_origin": r["primary_origin"],
                    "source_refs": r["sources"],
                    "schema_version": PARQUET_SCHEMA_VERSION,
                }
            )
            canonical_rows.append(
                {
                    "inst_id": inst_id,
                    "open_time_ms": r["open_time_ms"],
                    "close_time_ms": r["close_time_ms"],
                    "open": format_decimal(r["open"]),
                    "high": format_decimal(r["high"]),
                    "low": format_decimal(r["low"]),
                    "close": format_decimal(r["close"]),
                    "volume_contracts": format_decimal(r["volume_contracts"]),
                    "is_masked": is_masked,
                    "overlap_verified": r["overlap_verified"],
                    "primary_origin": r["primary_origin"],
                    "source_refs": r["sources"],
                }
            )
    table = pa.Table.from_pylist(ordered, schema=CANDLES_PARQUET_SCHEMA)
    pq.write_table(table, path, compression="zstd", write_statistics=True)
    return canonical_json_sha256(canonical_rows)


def _write_funding_parquet(path: Path, rows_by_inst: dict[str, list[dict]]) -> str:
    ordered: list[dict] = []
    canonical_rows: list[dict] = []
    for inst_id in sorted(rows_by_inst):
        for r in sorted(rows_by_inst[inst_id], key=lambda item: item["scheduled_time_ms"]):
            ordered.append(
                {
                    "inst_id": inst_id,
                    "scheduled_time": datetime.fromtimestamp(r["scheduled_time_ms"] / 1000, UTC),
                    "settlement_time": datetime.fromtimestamp(r["settlement_time_ms"] / 1000, UTC),
                    "realized_rate": _scale_18(r["realized_rate"]),
                    "overlap_verified": r["overlap_verified"],
                    "primary_origin": r["primary_origin"],
                    "schedule_exception_source": r["schedule_exception_source"],
                    "source_refs": r["sources"],
                    "schema_version": PARQUET_SCHEMA_VERSION,
                }
            )
            canonical_rows.append(
                {
                    "inst_id": inst_id,
                    "scheduled_time_ms": r["scheduled_time_ms"],
                    "settlement_time_ms": r["settlement_time_ms"],
                    "realized_rate": format_decimal(r["realized_rate"]),
                    "overlap_verified": r["overlap_verified"],
                    "primary_origin": r["primary_origin"],
                    "schedule_exception_source": r["schedule_exception_source"],
                    "source_refs": r["sources"],
                }
            )
    table = pa.Table.from_pylist(ordered, schema=FUNDING_PARQUET_SCHEMA)
    pq.write_table(table, path, compression="zstd", write_statistics=True)
    return canonical_json_sha256(canonical_rows)


def _write_oi_parquet(path: Path, rows_by_inst: dict[str, list[dict]]) -> str:
    ordered: list[dict] = []
    canonical_rows: list[dict] = []
    for inst_id in sorted(rows_by_inst):
        by_ts: dict[int, list[dict]] = {}
        for r in rows_by_inst[inst_id]:
            by_ts.setdefault(r["observation_time_ms"], []).append(r)
        for ts_ms in sorted(by_ts):
            group = by_ts[ts_ms]
            if len({g["oi_contracts"] for g in group}) > 1:
                continue
            sources = sorted({g["source"] for g in group})
            val = group[0]["oi_contracts"]
            ordered.append(
                {
                    "inst_id": inst_id,
                    "observation_time": datetime.fromtimestamp(ts_ms / 1000, UTC),
                    "available_from": datetime.fromtimestamp(ts_ms / 1000, UTC),
                    "source_interval": "1H",
                    "oi_contracts": _scale_18(val),
                    "source_refs": sources,
                    "schema_version": PARQUET_SCHEMA_VERSION,
                }
            )
            canonical_rows.append(
                {
                    "inst_id": inst_id,
                    "observation_time_ms": ts_ms,
                    "available_from_ms": ts_ms,
                    "source_interval": "1H",
                    "oi_contracts": format_decimal(val),
                    "source_refs": sources,
                }
            )
    table = pa.Table.from_pylist(ordered, schema=OI_PARQUET_SCHEMA)
    pq.write_table(table, path, compression="zstd", write_statistics=True)
    return canonical_json_sha256(canonical_rows)


def verify_snapshot_file_hashes(snapshot_dir: Path, manifest: dict) -> None:
    def _check(rel_path: str, expected_sha256: str) -> None:
        target = snapshot_dir / rel_path
        if not target.is_file():
            raise ValueError(f"Missing snapshot file: {target}")
        actual = hashlib.sha256(target.read_bytes()).hexdigest()
        if actual != expected_sha256:
            raise ValueError(f"File SHA-256 mismatch for {rel_path}: expected {expected_sha256}, got {actual}")

    for inst_meta in manifest["instruments"].values():
        _check(inst_meta["path"], inst_meta["file_sha256"])

    for ev_meta in manifest["evidence"].values():
        _check(ev_meta["path"], ev_meta["file_sha256"])

    for ser_meta in manifest["series"].values():
        _check(ser_meta["path"], ser_meta["file_sha256"])

    for inst_raw in manifest["raw"].values():
        for key in ("rest_1h", "dec18_2022_1m", "rest_funding", "rest_oi"):
            _check(inst_raw[key]["path"], inst_raw[key]["file_sha256"])
        for arch in inst_raw["candle_archives"]:
            _check(arch["path"], arch["file_sha256"])
        for arch in inst_raw["funding_archives"]:
            _check(arch["path"], arch["file_sha256"])


def assemble_snapshot(
    *,
    store: Path,
    snapshot_id: str,
    as_of_ms: int | None = None,
    window_start_ms: int = APPROVED_WINDOW_START_MS,
    outages: Iterable[OutageRecord] = DEFAULT_OUTAGES,
    contract_notices: list[dict] | None = None,
    schedule_rules: Iterable[ScheduleRule] = DEFAULT_SCHEDULE,
    schedule_exceptions: Iterable[ScheduleException] = DEFAULT_SCHEDULE_EXCEPTIONS,
    okx_client: httpx.Client | None = None,
    cdn_client: httpx.Client | None = None,
    sleep=time.sleep,
) -> Path:
    validate_snapshot_id(snapshot_id)
    snapshots_dir = store / "snapshots"
    snapshots_dir.mkdir(parents=True, exist_ok=True)
    destination = snapshots_dir / snapshot_id
    if destination.exists():
        raise FileExistsError(f"Snapshot already exists: {destination}")

    staging = snapshots_dir / f".incomplete-{snapshot_id}"
    staging.mkdir(parents=True, exist_ok=True)
    state_path = staging / "state.json"
    outages, schedule_rules, schedule_exceptions = tuple(outages), tuple(schedule_rules), tuple(schedule_exceptions)
    from dataclasses import asdict
    config_hash = canonical_json_sha256({
        "outages": serialize_outage_list(outages), "notices": contract_notices or [],
        "rules": [asdict(r) for r in schedule_rules], "exceptions": [asdict(e) for e in schedule_exceptions],
    })

    if state_path.is_file():
        state = json.loads(state_path.read_bytes())
        if state["configuration_canonical_sha256"] != config_hash:
            raise ValueError("Snapshot configuration changed since acquisition began")
        frozen_as_of_ms = int(state["as_of_ms"])
        frozen_window_start_ms = int(state["window_start_ms"])
    else:
        frozen_as_of_ms = int(time.time() * 1000) if as_of_ms is None else int(as_of_ms)
        frozen_window_start_ms = int(window_start_ms)
        state = {
            "snapshot_id": snapshot_id,
            "configuration_canonical_sha256": config_hash,
            "as_of_ms": frozen_as_of_ms,
            "frozen_window_end_ms": (frozen_as_of_ms // HOUR) * HOUR,
            "window_start_ms": frozen_window_start_ms,
            "instruments": {},
            "discovery": None,
            "raw": {inst: {} for inst in INSTRUMENTS},
        }
        _write_state(staging, state)

    frozen_window_end_ms = (frozen_as_of_ms // HOUR) * HOUR
    dec18_start_ms = iso_to_ms("2022-12-18T07:00:00+00:00")
    dec18_end_ms = iso_to_ms("2022-12-18T20:00:00+00:00")
    cat_begin_ms = iso_to_ms("2026-09-01T00:00:00+00:00")
    cat_end_ms = iso_to_ms("2026-11-30T23:59:59+00:00")

    def _run_with_clients(pub_client: httpx.Client, dl_client: httpx.Client) -> None:
        # 1. Instruments
        (staging / "instruments").mkdir(parents=True, exist_ok=True)
        for inst_id in INSTRUMENTS:
            saved = state["instruments"].get(inst_id)
            if _file_valid(staging, saved):
                continue
            page, response = read_public(
                pub_client, "/api/v5/public/instruments", {"instType": "SWAP", "instId": inst_id}, sleep
            )
            if "error" in page or response is None:
                raise ValueError(f"{inst_id}: {page.get('error', 'missing instrument response')}")
            retrieved_at = datetime.now(UTC).isoformat()
            terms = contract_terms(response.json(), inst_id)
            rel = Path("instruments") / f"{inst_id}.json"
            (staging / rel).write_bytes(response.content)
            f_sha = hashlib.sha256(response.content).hexdigest()
            state["instruments"][inst_id] = {
                "terms": terms,
                "retrieved_at": retrieved_at,
                "url": str(response.request.url),
                "path": rel.as_posix(),
                "sha256": f_sha,
                "file_sha256": f_sha,
            }
            _write_state(staging, state)

        # 2. Source discovery inventory
        (staging / "evidence").mkdir(parents=True, exist_ok=True)
        if not _file_valid(staging, state.get("discovery")):
            mini_manifest = {"snapshot_id": snapshot_id, "instruments": state["instruments"]}
            disc_doc = inventory(partial(get_page, pub_client, sleep=sleep), mini_manifest, frozen_as_of_ms)
            disc_rel = Path("evidence") / "discovery.json"
            disc_bytes = (json.dumps(disc_doc, indent=2) + "\n").encode("utf-8")
            (staging / disc_rel).write_bytes(disc_bytes)
            state["discovery"] = {
                "path": disc_rel.as_posix(),
                "file_sha256": hashlib.sha256(disc_bytes).hexdigest(),
            }
            _write_state(staging, state)
        discovery_doc = json.loads((staging / state["discovery"]["path"]).read_bytes())

        # 3. Per-instrument REST & archive raw inputs
        for inst_id in INSTRUMENTS:
            inst_raw_state = state["raw"].setdefault(inst_id, {})
            raw_dir = staging / "raw" / inst_id
            (raw_dir / "candle_archives").mkdir(parents=True, exist_ok=True)
            (raw_dir / "funding_archives").mkdir(parents=True, exist_ok=True)
            c_size = _contract_size_from_terms(state["instruments"][inst_id]["terms"])

            # 3a. Primary REST 1H candles (back through frozen_window_start_ms)
            if not _file_valid(staging, inst_raw_state.get("rest_1h")):
                r1h = fetch_rest_candles(
                    pub_client,
                    inst_id,
                    as_of_ms=frozen_as_of_ms,
                    stop_before_ms=frozen_window_start_ms,
                    bar="1H",
                    bar_ms=HOUR,
                    contract_size=c_size,
                    sleep=sleep,
                )
                if r1h["termination"] not in {"reached_stop", "empty"}:
                    raise ValueError(f"{inst_id} REST 1H pagination terminated as {r1h['termination']}")
                rel = Path("raw") / inst_id / "rest_1h_pages.json"
                raw_bytes = (json.dumps(r1h["raw_pages"]) + "\n").encode("utf-8")
                (staging / rel).write_bytes(raw_bytes)
                inst_raw_state["rest_1h"] = {
                    "path": rel.as_posix(),
                    "file_sha256": hashlib.sha256(raw_bytes).hexdigest(),
                    "termination": r1h["termination"],
                    "page_count": r1h["page_count"],
                    "oldest": r1h["oldest"],
                    "newest": r1h["newest"],
                }
                _write_state(staging, state)

            # 3b. Dec 18, 2022 1m halt measurement pages
            if not _file_valid(staging, inst_raw_state.get("dec18_2022_1m")):
                d18 = fetch_rest_candles(
                    pub_client,
                    inst_id,
                    as_of_ms=dec18_end_ms,
                    stop_before_ms=dec18_start_ms,
                    bar="1m",
                    bar_ms=MINUTE,
                    contract_size=c_size,
                    sleep=sleep,
                )
                if d18["termination"] not in {"reached_stop", "empty"}:
                    raise ValueError(f"{inst_id} Dec 18 1m pagination terminated as {d18['termination']}")
                rel = Path("raw") / inst_id / "dec18_2022_1m_pages.json"
                raw_bytes = (json.dumps(d18["raw_pages"]) + "\n").encode("utf-8")
                (staging / rel).write_bytes(raw_bytes)
                inst_raw_state["dec18_2022_1m"] = {
                    "path": rel.as_posix(),
                    "file_sha256": hashlib.sha256(raw_bytes).hexdigest(),
                    "termination": d18["termination"],
                    "page_count": d18["page_count"],
                }
                _write_state(staging, state)

            # 3c. Paginated REST realized funding
            if not _file_valid(staging, inst_raw_state.get("rest_funding")):
                rfund = fetch_rest_funding(pub_client, inst_id, frozen_as_of_ms, sleep=sleep)
                if rfund["termination"] != "empty":
                    raise ValueError(f"{inst_id} REST funding pagination terminated as {rfund['termination']}")
                rel = Path("raw") / inst_id / "rest_funding_pages.json"
                raw_bytes = (json.dumps(rfund["raw_pages"], indent=2) + "\n").encode("utf-8")
                (staging / rel).write_bytes(raw_bytes)
                inst_raw_state["rest_funding"] = {
                    "path": rel.as_posix(),
                    "file_sha256": hashlib.sha256(raw_bytes).hexdigest(),
                    "termination": rfund["termination"],
                    "oldest": rfund["oldest"],
                    "newest": rfund["newest"],
                }
                _write_state(staging, state)

            # 3d. Paginated REST hourly OI + catalog OI probe
            if not _file_valid(staging, inst_raw_state.get("rest_oi")):
                roi = fetch_rest_open_interest(
                    pub_client, inst_id, as_of_ms=frozen_as_of_ms, contract_size=c_size, sleep=sleep
                )
                if roi["termination"] != "empty":
                    raise ValueError(f"{inst_id} REST OI pagination terminated as {roi['termination']}")
                cat_status = probe_oi_archive_catalog(
                    pub_client, inst_id, begin_ms=cat_begin_ms, end_ms=cat_end_ms, sleep=sleep
                )
                rel = Path("raw") / inst_id / "rest_oi_pages.json"
                raw_bytes = (json.dumps(roi["raw_pages"], indent=2) + "\n").encode("utf-8")
                (staging / rel).write_bytes(raw_bytes)
                inst_raw_state["rest_oi"] = {
                    "path": rel.as_posix(),
                    "file_sha256": hashlib.sha256(raw_bytes).hexdigest(),
                    "termination": roi["termination"],
                    "oldest": roi["oldest"],
                    "newest": roi["newest"],
                    "archive_catalog": cat_status,
                }
                _write_state(staging, state)

            # 3e. July 2023+ candle cross-check archives
            prev_c_arch = {a["filename"]: a for a in inst_raw_state.get("candle_archives", [])}
            c_arch_list: list[dict] = []
            for item in _deduplicated_candle_archives(discovery_doc, inst_id):
                fname = item["filename"]
                existing_meta = prev_c_arch.get(fname)
                if _file_valid(staging, existing_meta):
                    c_arch_list.append(existing_meta)  # type: ignore[arg-type]
                    continue
                dl = download_archive_bytes(dl_client, item["url"], sleep=sleep)
                if "error" in dl:
                    raise ValueError(f"Failed downloading {fname}: {dl['error']}")
                rel = Path("raw") / inst_id / "candle_archives" / fname
                (staging / rel).write_bytes(dl["content"])
                c_arch_list.append(
                    {
                        "filename": fname,
                        "url": item["url"],
                        "path": rel.as_posix(),
                        "retrieved_at": dl["at"],
                        "file_sha256": dl["sha256"],
                        "size_bytes": dl["size_bytes"],
                        "attempts": dl["attempts"],
                    }
                )
                inst_raw_state["candle_archives"] = list(c_arch_list)
                _write_state(staging, state)
            inst_raw_state["candle_archives"] = c_arch_list

            # 3f. All monthly funding archives
            prev_f_arch = {a["filename"]: a for a in inst_raw_state.get("funding_archives", [])}
            f_arch_list: list[dict] = []
            for item in _deduplicated_funding_files(discovery_doc, inst_id):
                fname = item["filename"]
                existing_meta = prev_f_arch.get(fname)
                if _file_valid(staging, existing_meta):
                    f_arch_list.append(existing_meta)  # type: ignore[arg-type]
                    continue
                dl = download_archive_bytes(dl_client, item["url"], sleep=sleep)
                if "error" in dl:
                    raise ValueError(f"Failed downloading {fname}: {dl['error']}")
                rel = Path("raw") / inst_id / "funding_archives" / fname
                (staging / rel).write_bytes(dl["content"])
                f_arch_list.append(
                    {
                        "filename": fname,
                        "url": item["url"],
                        "path": rel.as_posix(),
                        "retrieved_at": dl["at"],
                        "file_sha256": dl["sha256"],
                        "size_bytes": dl["size_bytes"],
                        "attempts": dl["attempts"],
                    }
                )
                inst_raw_state["funding_archives"] = list(f_arch_list)
                _write_state(staging, state)
            inst_raw_state["funding_archives"] = f_arch_list
            _write_state(staging, state)

    if okx_client is not None and cdn_client is not None:
        _run_with_clients(okx_client, cdn_client)
    else:
        with PublicAPI(flag="0") as live_okx, httpx.Client(timeout=60.0, follow_redirects=True) as live_cdn:
            _run_with_clients(live_okx, live_cdn)

    # 4. Write versioned outage list, hourly mask, and contract notices
    outages_list = list(outages)
    outages_doc = serialize_outage_list(outages_list)
    outages_bytes = (json.dumps(outages_doc, indent=2) + "\n").encode("utf-8")
    outages_rel = Path("evidence") / "outages.json"
    (staging / outages_rel).write_bytes(outages_bytes)
    outages_file_sha = hashlib.sha256(outages_bytes).hexdigest()
    outages_canon_sha = outage_list_canonical_digest(outages_list)

    outage_eval = evaluate_outages(
        outages=outages_list,
        window_start_ms=frozen_window_start_ms,
        window_end_ms=frozen_window_end_ms,
        outages_file_sha256=outages_file_sha,
    )
    mask_doc = {
        "schema_version": OUTAGE_SCHEMA_VERSION,
        "outage_list_canonical_sha256": outages_canon_sha,
        "outages_file_sha256": outages_file_sha,
        "window_start_ms": frozen_window_start_ms,
        "window_end_ms": frozen_window_end_ms,
        "window_start_utc": ms_to_iso(frozen_window_start_ms),
        "window_end_utc": ms_to_iso(frozen_window_end_ms),
        "masked_hours_utc": {
            inst: outage_eval["instruments"][inst]["masked_hours_utc"] for inst in INSTRUMENTS
        },
    }
    mask_bytes = (json.dumps(mask_doc, indent=2) + "\n").encode("utf-8")
    mask_rel = Path("evidence") / "hourly_mask.json"
    (staging / mask_rel).write_bytes(mask_bytes)
    mask_file_sha = hashlib.sha256(mask_bytes).hexdigest()

    notices_list = list(contract_notices or [])
    notices_bytes = (json.dumps(notices_list, indent=2) + "\n").encode("utf-8")
    notices_rel = Path("evidence") / "contract_notices.json"
    (staging / notices_rel).write_bytes(notices_bytes)
    notices_file_sha = hashlib.sha256(notices_bytes).hexdigest()
    notices_canon_sha = canonical_json_sha256(notices_list)

    schedule_config = {
        "rules": [
            {"effective_from_ms": r.effective_from_ms, "interval_hours": r.interval_hours, "source": r.source}
            for r in schedule_rules
        ],
        "exceptions": [
            {
                "scheduled_time_ms": e.scheduled_time_ms,
                "actual_settlement_time_ms": e.actual_settlement_time_ms,
                "inst_ids": list(e.inst_ids),
                "source": e.source,
                "reason": e.reason,
            }
            for e in schedule_exceptions
        ],
    }
    sched_bytes = (json.dumps(schedule_config, indent=2) + "\n").encode("utf-8")
    sched_rel = Path("evidence") / "funding_schedule.json"
    (staging / sched_rel).write_bytes(sched_bytes)
    sched_file_sha = hashlib.sha256(sched_bytes).hexdigest()
    sched_canon_sha = canonical_json_sha256(schedule_config)

    # 5. Normalize series and write deterministic Parquet tables
    (staging / "series").mkdir(parents=True, exist_ok=True)
    candle_rows_by_inst: dict[str, list[dict]] = {}
    funding_rows_by_inst: dict[str, list[dict]] = {}
    oi_rows_by_inst: dict[str, list[dict]] = {}
    masked_by_inst = {
        inst: set(outage_eval["instruments"][inst]["masked_hours_ms"]) for inst in INSTRUMENTS
    }

    reconciliation = {}
    for inst_id in INSTRUMENTS:
        inst_raw = state["raw"][inst_id]
        c_size = _contract_size_from_terms(state["instruments"][inst_id]["terms"])

        # Candles
        r1h_pages = json.loads((staging / inst_raw["rest_1h"]["path"]).read_bytes())
        rest_c_rows: list[dict] = []
        rest_c_defects: list[dict] = []
        for page in r1h_pages:
            src = f"rest:{inst_id}:1H:page-{page['index']}#{page['sha256']}"
            parsed_c = parse_rest_candle_rows(page["data"], inst_id, src, contract_size=c_size, bar_ms=HOUR)
            rest_c_rows.extend(parsed_c["rows"])
            rest_c_defects.extend(parsed_c["defects"])

        arch_hours = derive_archive_hours([], inst_id)
        arch_m_defects: list[dict] = []
        for arch_meta in inst_raw["candle_archives"]:
            zbytes = (staging / arch_meta["path"]).read_bytes()
            src = f"archive:{arch_meta['filename']}#{arch_meta['file_sha256']}"
            parsed_m = parse_archive_minute_zip(zbytes, inst_id, src, contract_size=c_size)
            chunk = derive_archive_hours(parsed_m["rows"], inst_id)
            if arch_hours["complete_hours"].keys() & chunk["complete_hours"].keys():
                raise ValueError("Overlapping monthly candle archives")
            arch_hours["complete_hours"].update(chunk["complete_hours"])
            for key in ("partial_hours", "minute_conflicts"):
                arch_hours[key].extend(chunk[key])
            arch_m_defects.extend(parsed_m["defects"])


        rec_candles = reconcile_candles(
            inst_id=inst_id,
            rest_rows=rest_c_rows,
            window_start_ms=frozen_window_start_ms,
            window_end_ms=frozen_window_end_ms,
            archive_hours=arch_hours,
            rest_defects=rest_c_defects,
            archive_defects=arch_m_defects,
        )
        candle_rows_by_inst[inst_id] = [
            r
            for r in rec_candles["rows"]
            if frozen_window_start_ms <= r["open_time_ms"] < frozen_window_end_ms
        ]

        # Funding
        rf_pages = json.loads((staging / inst_raw["rest_funding"]["path"]).read_bytes())
        rest_f_rows: list[dict] = []
        f_defects: list[dict] = []
        for page in rf_pages:
            src = f"rest:{inst_id}:page-{page['index']}#{page['sha256']}"
            valid_f, def_f = parse_rest_funding_rows(page["data"], inst_id, source=src)
            rest_f_rows.extend(valid_f)
            f_defects.extend(def_f)

        arch_f_rows: list[dict] = []
        for arch_meta in inst_raw["funding_archives"]:
            zbytes = (staging / arch_meta["path"]).read_bytes()
            src = f"archive:{arch_meta['filename']}#{arch_meta['file_sha256']}"
            parsed_f = parse_archive_funding_zip(zbytes, inst_id, source=src)
            arch_f_rows.extend(parsed_f["rows"])
            f_defects.extend(parsed_f["defects"])

        rec_funding = reconcile_funding(
            inst_id=inst_id,
            archive_rows=arch_f_rows,
            rest_rows=rest_f_rows,
            as_of_ms=frozen_as_of_ms,
            window_start_ms=frozen_window_start_ms,
            window_end_ms=frozen_window_end_ms,
            schedule_rules=schedule_rules,
            schedule_exceptions=schedule_exceptions,
            parse_defects=f_defects,
        )
        funding_rows_by_inst[inst_id] = [
            r
            for r in rec_funding["rows"]
            if frozen_window_start_ms <= r["scheduled_time_ms"] < frozen_window_end_ms
        ]

        # Open interest
        roi_pages = json.loads((staging / inst_raw["rest_oi"]["path"]).read_bytes())
        oi_defects = []
        oi_rows: list[dict] = []
        for page in roi_pages:
            src = f"rest:{inst_id}:oi:page-{page['index']}#{page['sha256']}"
            parsed_oi = parse_rest_oi_rows(page["data"], inst_id, src, contract_size=c_size)
            oi_defects.extend(parsed_oi["defects"])
            oi_rows.extend(
                r
                for r in parsed_oi["rows"]
                if frozen_window_start_ms <= r["observation_time_ms"] < frozen_window_end_ms
            )
        oi_rows_by_inst[inst_id] = oi_rows
        reconciliation[inst_id] = {
            "candles": {k:v for k,v in rec_candles.items() if k != "rows"},
            "funding": {k:v for k,v in rec_funding.items() if k != "rows"},
            "oi_defects": oi_defects,
        }

    candles_pq_rel = Path("series") / "candles.parquet"
    funding_pq_rel = Path("series") / "funding.parquet"
    oi_pq_rel = Path("series") / "open_interest.parquet"

    candles_canon_sha = _write_candles_parquet(staging / candles_pq_rel, candle_rows_by_inst, masked_by_inst)
    funding_canon_sha = _write_funding_parquet(staging / funding_pq_rel, funding_rows_by_inst)
    oi_canon_sha = _write_oi_parquet(staging / oi_pq_rel, oi_rows_by_inst)

    candles_pq_file_sha = hashlib.sha256((staging / candles_pq_rel).read_bytes()).hexdigest()
    funding_pq_file_sha = hashlib.sha256((staging / funding_pq_rel).read_bytes()).hexdigest()
    oi_pq_file_sha = hashlib.sha256((staging / oi_pq_rel).read_bytes()).hexdigest()

    audit_path = Path("evidence/reconciliation.json")
    audit_bytes = json.dumps(reconciliation, indent=2, default=str).encode()
    (staging / audit_path).write_bytes(audit_bytes)
    manifest = {
        "schema_version": SNAPSHOT_SCHEMA_VERSION,
        "parser_version": PARQUET_SCHEMA_VERSION,
        "snapshot_id": snapshot_id,
        "as_of_ms": frozen_as_of_ms,
        "as_of_utc": ms_to_iso(frozen_as_of_ms),
        "window_start_ms": frozen_window_start_ms,
        "window_start_utc": ms_to_iso(frozen_window_start_ms),
        "frozen_window_end_ms": frozen_window_end_ms,
        "frozen_window_end_utc": ms_to_iso(frozen_window_end_ms),
        "window_start_rationale": (
            "2022-03-01T00:00:00Z is the first complete OKX monthly funding archive month "
            "(2021-10..2021-12 archives are absent; 2022-01 starts 2022-01-16T16:00:00Z; "
            "2022-02 misses 2022-02-25T08:00:00Z)."
        ),
        "instruments": state["instruments"],
        "evidence": {
            "discovery": state["discovery"],
            "reconciliation": {"path": audit_path.as_posix(), "file_sha256": hashlib.sha256(audit_bytes).hexdigest()},
            "outages": {
                "path": outages_rel.as_posix(),
                "file_sha256": outages_file_sha,
                "outage_list_canonical_sha256": outages_canon_sha,
            },
            "hourly_mask": {
                "path": mask_rel.as_posix(),
                "file_sha256": mask_file_sha,
                "outage_list_canonical_sha256": outages_canon_sha,
            },
            "contract_notices": {
                "path": notices_rel.as_posix(),
                "file_sha256": notices_file_sha,
                "contract_notices_canonical_sha256": notices_canon_sha,
            },
            "funding_schedule": {
                "path": sched_rel.as_posix(),
                "file_sha256": sched_file_sha,
                "funding_schedule_canonical_sha256": sched_canon_sha,
            },
        },
        "series": {
            "candles": {
                "path": candles_pq_rel.as_posix(),
                "file_sha256": candles_pq_file_sha,
                "normalized_candles_canonical_sha256": candles_canon_sha,
                "row_count": sum(len(v) for v in candle_rows_by_inst.values()),
            },
            "funding": {
                "path": funding_pq_rel.as_posix(),
                "file_sha256": funding_pq_file_sha,
                "normalized_funding_canonical_sha256": funding_canon_sha,
                "row_count": sum(len(v) for v in funding_rows_by_inst.values()),
            },
            "open_interest": {
                "path": oi_pq_rel.as_posix(),
                "file_sha256": oi_pq_file_sha,
                "normalized_oi_canonical_sha256": oi_canon_sha,
                "row_count": sum(len(v) for v in oi_rows_by_inst.values()),
            },
        },
        "digests": {
            "outage_list_canonical_sha256": outages_canon_sha,
            "outages_file_sha256": outages_file_sha,
            "hourly_mask_file_sha256": mask_file_sha,
            "contract_notices_canonical_sha256": notices_canon_sha,
            "contract_notices_file_sha256": notices_file_sha,
            "funding_schedule_canonical_sha256": sched_canon_sha,
            "funding_schedule_file_sha256": sched_file_sha,
            "normalized_candles_canonical_sha256": candles_canon_sha,
            "candles_parquet_file_sha256": candles_pq_file_sha,
            "normalized_funding_canonical_sha256": funding_canon_sha,
            "funding_parquet_file_sha256": funding_pq_file_sha,
            "normalized_oi_canonical_sha256": oi_canon_sha,
            "open_interest_parquet_file_sha256": oi_pq_file_sha,
        },
        "raw": state["raw"],
    }

    manifest_path_staging = staging / "manifest.json"
    manifest_path_staging.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    verify_snapshot_file_hashes(staging, manifest)
    staging.rename(destination)
    return destination / "manifest.json"
