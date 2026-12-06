"""Load the approved Stage 0 source without deriving any targets."""

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pyarrow.parquet as pq

from okx_lab.market_data.instruments import INSTRUMENTS
from okx_lab.market_data.snapshot import canonical_json_sha256

SNAPSHOT_ID = "stage-0-first"
HOUR = timedelta(hours=1)
PRICE_FIELDS = ("open", "high", "low", "close")


@dataclass(frozen=True)
class Hour:
    inst_id: str
    bar_open_utc: datetime
    masked: bool = False
    ohlc: tuple[Decimal, ...] | None = None
    volume_usdt: Decimal | None = None
    volume_sources: tuple[str, ...] = ()

    @property
    def decision_utc(self) -> datetime:
        return self.bar_open_utc + HOUR

    @property
    def available(self) -> bool:
        return self.ohlc is not None and not self.masked


@dataclass(frozen=True)
class Funding:
    settlement_time: datetime
    realized_rate: Decimal


@dataclass(frozen=True)
class Inputs:
    hours: dict[str, tuple[Hour, ...]]
    funding: dict[str, tuple[Funding, ...]]
    input_file_sha256: dict[str, str]
    outage_list_canonical_sha256: str
    missing_quote_hours: dict[str, tuple[datetime, ...]]


def extract_quote_volumes(
    primary: dict[datetime, tuple[Decimal, ...]], pages: Iterable[dict]
) -> dict[datetime, tuple[Decimal, tuple[str, ...]]]:
    matches: dict[datetime, tuple[Decimal, set[str]]] = {}
    for page in pages:
        source = f"page-{page['index']}#{page['sha256']}"
        for row in page["data"]:
            if len(row) < 9 or row[8] != "1":
                continue
            try:
                time = datetime.fromtimestamp(int(row[0]) / 1000, UTC)
                if time not in primary:
                    continue
                prices = tuple(Decimal(value) for value in row[1:5])
                volume = Decimal(row[7])
            except (InvalidOperation, TypeError, ValueError, OverflowError, OSError):
                continue
            if prices != primary[time] or not volume.is_finite() or volume < 0:
                continue
            saved, sources = matches.setdefault(time, (volume, set()))
            if saved != volume:
                raise ValueError(f"Conflicting confirmed quote volumes at {time.isoformat()}")
            sources.add(source)
    return {time: (volume, tuple(sorted(sources))) for time, (volume, sources) in matches.items()}


def load_snapshot(directory: Path) -> Inputs:
    manifest_path = directory / "manifest.json"
    if not manifest_path.is_file():
        raise ValueError(f"Expected {SNAPSHOT_ID} snapshot manifest at {manifest_path}")
    contents = manifest_path.read_bytes()
    manifest = json.loads(contents)
    if manifest["snapshot_id"] != SNAPSHOT_ID:
        raise ValueError(f"Expected snapshot {SNAPSHOT_ID}")
    hashes = {"manifest.json": hashlib.sha256(contents).hexdigest()}

    def read(meta: dict) -> bytes:
        path = (directory / meta["path"]).resolve()
        if not path.is_relative_to(directory.resolve()):
            raise ValueError(f"Snapshot path escapes source directory: {meta['path']}")
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest != meta["file_sha256"]:
            raise ValueError(f"Snapshot file checksum mismatch: {meta['path']}")
        hashes[meta["path"]] = digest
        return data

    from pyarrow import BufferReader

    series = manifest["series"]
    candles = pq.read_table(BufferReader(read(series["candles"])), columns=[
        "inst_id", "open_time", "close_time", *PRICE_FIELDS, "is_masked"
    ]).to_pylist()
    settlements = pq.read_table(BufferReader(read(series["funding"])), columns=[
        "inst_id", "settlement_time", "realized_rate"
    ]).to_pylist()
    evidence = manifest["evidence"]
    mask = json.loads(read(evidence["hourly_mask"]))
    outages = json.loads(read(evidence["outages"]))
    canonical_digest = canonical_json_sha256(outages)
    if (canonical_digest != mask["outage_list_canonical_sha256"]
            or canonical_digest != manifest["digests"]["outage_list_canonical_sha256"]
            or mask["outages_file_sha256"] != evidence["outages"]["file_sha256"]):
        raise ValueError("Outage mask provenance mismatch")

    start = datetime.fromtimestamp(manifest["window_start_ms"] / 1000, UTC)
    end = datetime.fromtimestamp(manifest["frozen_window_end_ms"] / 1000, UTC)
    if (start >= end or start != start.replace(minute=0, second=0, microsecond=0)
            or end != end.replace(minute=0, second=0, microsecond=0)
            or mask["window_start_ms"] != manifest["window_start_ms"]
            or mask["window_end_ms"] != manifest["frozen_window_end_ms"]):
        raise ValueError("Invalid snapshot or outage mask window")
    grid = tuple(start + i * HOUR for i in range((end - start) // HOUR))
    hours, funding, missing = {}, {}, {}
    for inst in INSTRUMENTS:
        masks = {datetime.fromisoformat(value) for value in mask["masked_hours_utc"][inst]}
        primary = {}
        for candle in candles:
            if candle["inst_id"] != inst:
                continue
            time = candle["open_time"]
            if (time in primary or not start <= time < end or (time - start) % HOUR
                    or candle["close_time"] != time + HOUR or candle["is_masked"] != (time in masks)):
                raise ValueError(f"{inst}: invalid candle key, close time or outage mask at {time}")
            primary[time] = tuple(candle[field] for field in PRICE_FIELDS)
        pages = json.loads(read(manifest["raw"][inst]["rest_1h"]))
        volume = extract_quote_volumes(primary, pages)
        hours[inst] = tuple(Hour(inst, time, time in masks, primary.get(time), *volume.get(time, (None, ())))
                            for time in grid)
        missing[inst] = tuple(row.bar_open_utc for row in hours[inst] if row.available and row.volume_usdt is None)
        funding[inst] = tuple(sorted(
            (Funding(row["settlement_time"], row["realized_rate"]) for row in settlements if row["inst_id"] == inst),
            key=lambda event: event.settlement_time,
        ))
    return Inputs(hours, funding, hashes, canonical_digest, missing)
