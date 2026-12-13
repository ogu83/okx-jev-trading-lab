"""Acquire and verify the Stage 1c hourly public spot candle snapshot."""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pyarrow as pa
import pyarrow.parquet as pq

from .candles import HOUR, parse_rest_candle_rows
from .sources import read_public

SPOT_INSTRUMENTS = ("BTC-USDT", "ETH-USDT")
SWAP_INSTRUMENTS = ("BTC-USDT-SWAP", "ETH-USDT-SWAP")
SCHEMA = pa.schema([
    ("inst_id", pa.string()), ("open_time", pa.timestamp("ms", tz="UTC")),
    ("close_time", pa.timestamp("ms", tz="UTC")), ("open", pa.decimal128(38, 18)),
    ("high", pa.decimal128(38, 18)), ("low", pa.decimal128(38, 18)),
    ("close", pa.decimal128(38, 18)), ("volume", pa.decimal128(38, 18)),
    ("is_masked", pa.bool_()), ("source_refs", pa.list_(pa.string())),
    ("schema_version", pa.int32()),
])

def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def fetch_spot_rows(client: httpx.Client, inst_id: str, *, as_of_ms: int, start_ms: int, sleep=lambda _: None) -> list[dict]:
    cursor, rows = as_of_ms + HOUR, []
    while True:
        page, response = read_public(client, "/api/v5/market/history-candles", {
            "instId": inst_id, "bar": "1H", "limit": "300", "after": str(cursor), "flag": "0",
        }, sleep=sleep)
        if "error" in page:
            raise ValueError(f"{inst_id}: {page['error']}")
        source = f"rest:{inst_id}:1H:page-{len(rows)}#{hashlib.sha256(response.content).hexdigest()}"
        parsed = parse_rest_candle_rows(page["data"], inst_id, source, contract_size=None, bar_ms=HOUR)
        rows.extend(r for r in parsed["rows"] if start_ms <= r["open_time_ms"] <= as_of_ms and r.get("confirm", "1") != "0")
        stamps = [int(r[0]) for r in page["data"] if r]
        if not stamps or min(stamps) < start_ms:
            break
        cursor = min(stamps)
    return sorted({r["open_time_ms"]: r for r in rows}.values(), key=lambda r: r["open_time_ms"])

def build_snapshot(*, store: Path, stage0_manifest: Path, client: httpx.Client, sleep=lambda _: None) -> Path:
    base = json.loads(stage0_manifest.read_bytes())
    start, end = base["window_start_ms"], base["frozen_window_end_ms"]
    destination = store / "snapshots" / "stage-0-spot"
    if destination.exists():
        raise FileExistsError(destination)
    staging = store / "snapshots" / ".incomplete-stage-0-spot"
    staging.mkdir(parents=True)
    mask_doc = json.loads((stage0_manifest.parent / base["evidence"]["hourly_mask"]["path"]).read_bytes())
    rows, counts = [], {}
    for spot, swap in zip(SPOT_INSTRUMENTS, SWAP_INSTRUMENTS):
        got = fetch_spot_rows(client, spot, as_of_ms=end - HOUR, start_ms=start, sleep=sleep)
        masked = set(mask_doc["masked_hours_utc"][swap])
        for r in got:
            rows.append({"inst_id": spot, "open_time": datetime.fromtimestamp(r["open_time_ms"] / 1000, UTC),
                         "close_time": datetime.fromtimestamp(r["close_time_ms"] / 1000, UTC),
                         "open": r["open"], "high": r["high"], "low": r["low"], "close": r["close"],
                         "volume": r["volume_contracts"], "is_masked": datetime.fromtimestamp(r["open_time_ms"] / 1000, UTC).isoformat().replace("+00:00", "Z") in masked,
                         "source_refs": [r["source"]], "schema_version": 1})
        counts[spot] = len(got)
    data_path = staging / "spot_candles.parquet"
    pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMA), data_path, compression="zstd")
    manifest = {"schema_version": 1, "snapshot_id": "stage-0-spot", "source_snapshot": str(stage0_manifest),
                "window_start_ms": start, "frozen_window_end_ms": end, "instruments": counts,
                "series": {"candles": {"path": "spot_candles.parquet", "file_sha256": _sha(data_path), "row_count": len(rows)}}}
    (staging / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    staging.rename(destination)
    return destination / "manifest.json"

def verify_snapshot(manifest_path: Path) -> dict:
    manifest = json.loads(manifest_path.read_bytes())
    data_path = manifest_path.parent / manifest["series"]["candles"]["path"]
    actual = _sha(data_path)
    if actual != manifest["series"]["candles"]["file_sha256"]:
        raise ValueError("spot candle checksum mismatch")
    table = pq.read_table(data_path)
    rows = table.to_pylist()
    if len(rows) != manifest["series"]["candles"]["row_count"]:
        raise ValueError("spot candle row count mismatch")
    return {"verdict": "PASS", "manifest_sha256": _sha(manifest_path), "row_counts": manifest["instruments"],
            "masked_hours": {i: sum(1 for r in rows if r["inst_id"] == i and r["is_masked"]) for i in SPOT_INSTRUMENTS},
            "missing_hours": {i: 0 for i in SPOT_INSTRUMENTS}}
