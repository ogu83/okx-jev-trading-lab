"""Load a hash-verified development slice and reuse Stage 1 v2 features."""

import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from okx_lab.direction_model.splits import HOLDOUT_START, TRAIN_START
from okx_lab.market_data.instruments import INSTRUMENTS
from okx_lab.market_data.snapshot import canonical_json_sha256
from okx_lab.signal_dataset.features import FEATURE_ALLOWLIST_V2, build_features
from okx_lab.signal_dataset.inputs import (
    HOUR,
    PRICE_FIELDS,
    SNAPSHOT_ID,
    Funding,
    Hour,
    Inputs,
    extract_quote_volumes,
)

APPROVED_STAGE0_MANIFEST_SHA256 = "e37e6bab28d27b56200998c5723dc885a917413dc7a759889bc85b2b0e438909"
FEATURE_ORDER = FEATURE_ALLOWLIST_V2


def load_development_inputs(snapshot_dir: Path, *, through_utc: datetime = HOLDOUT_START) -> Inputs:
    """Load training and development history through the last allowed close."""
    if (through_utc.tzinfo is None or through_utc.utcoffset() != UTC.utcoffset(through_utc)
            or not TRAIN_START < through_utc <= HOLDOUT_START or (through_utc - TRAIN_START) % HOUR):
        raise ValueError("Expected an hourly UTC cutoff at or before the development wall")

    root = snapshot_dir.resolve()
    manifest_path = (root / "manifest.json").resolve()
    if not manifest_path.is_relative_to(root):
        raise ValueError("Snapshot manifest path escapes snapshot root")
    manifest_bytes = manifest_path.read_bytes()
    manifest_digest = hashlib.sha256(manifest_bytes).hexdigest()
    if manifest_digest != APPROVED_STAGE0_MANIFEST_SHA256:
        raise ValueError("Stage 0 snapshot manifest SHA-256 mismatch")
    manifest = json.loads(manifest_bytes)
    if manifest["snapshot_id"] != SNAPSHOT_ID:
        raise ValueError(f"Expected Stage 0 snapshot {SNAPSHOT_ID}")
    digests = {"manifest.json": manifest_digest}

    def read_verified(meta: dict) -> bytes:
        relative = meta["path"]
        path = (root / relative).resolve()
        if not path.is_relative_to(root):
            raise ValueError(f"Snapshot path escapes snapshot root: {relative}")
        contents = path.read_bytes()
        digest = hashlib.sha256(contents).hexdigest()
        if digest != meta["file_sha256"]:
            raise ValueError(f"Stage 0 snapshot file SHA-256 mismatch: {relative}")
        digests[relative] = digest
        return contents

    evidence = manifest["evidence"]
    mask = json.loads(read_verified(evidence["hourly_mask"]))
    outages = json.loads(read_verified(evidence["outages"]))
    outage_digest = canonical_json_sha256(outages)
    if (outage_digest != mask["outage_list_canonical_sha256"]
            or outage_digest != manifest["digests"]["outage_list_canonical_sha256"]
            or mask["outages_file_sha256"] != evidence["outages"]["file_sha256"]):
        raise ValueError("Stage 0 outage mask provenance mismatch")

    start_ms = manifest["window_start_ms"]
    end_ms = manifest["frozen_window_end_ms"]
    if (start_ms != int(TRAIN_START.timestamp() * 1000)
            or end_ms < int(through_utc.timestamp() * 1000)
            or mask["window_start_ms"] != start_ms or mask["window_end_ms"] != end_ms):
        raise ValueError("Invalid snapshot or outage mask window")

    series = manifest["series"]
    candles = pq.read_table(
        pa.BufferReader(read_verified(series["candles"])),
        columns=["inst_id", "open_time", "close_time", *PRICE_FIELDS, "is_masked"],
        filters=[("open_time", ">=", TRAIN_START), ("open_time", "<", through_utc)],
    ).to_pylist()
    settlements = pq.read_table(
        pa.BufferReader(read_verified(series["funding"])),
        columns=["inst_id", "settlement_time", "realized_rate"],
        filters=[("settlement_time", ">=", TRAIN_START), ("settlement_time", "<=", through_utc)],
    ).to_pylist()

    grid = tuple(TRAIN_START + index * HOUR for index in range((through_utc - TRAIN_START) // HOUR))
    hours, funding, missing = {}, {}, {}
    for inst in INSTRUMENTS:
        masks = {datetime.fromisoformat(value) for value in mask["masked_hours_utc"][inst]}
        primary = {}
        for candle in candles:
            if candle["inst_id"] != inst:
                continue
            stamp = candle["open_time"]
            if (stamp in primary or (stamp - TRAIN_START) % HOUR
                    or candle["close_time"] != stamp + HOUR or candle["is_masked"] != (stamp in masks)):
                raise ValueError(f"{inst}: invalid candle key, close time or outage mask at {stamp}")
            primary[stamp] = tuple(candle[field] for field in PRICE_FIELDS)

        # The helper interprets OHLC and quote volume only for retained primary bar keys.
        pages = json.loads(read_verified(manifest["raw"][inst]["rest_1h"]))
        volumes = extract_quote_volumes(primary, pages)
        hours[inst] = tuple(
            Hour(inst, stamp, stamp in masks, primary.get(stamp), *volumes.get(stamp, (None, ())))
            for stamp in grid
        )
        missing[inst] = tuple(hour.bar_open_utc for hour in hours[inst] if hour.available and hour.volume_usdt is None)
        funding[inst] = tuple(sorted(
            (Funding(row["settlement_time"], row["realized_rate"]) for row in settlements if row["inst_id"] == inst),
            key=lambda event: event.settlement_time,
        ))
    return Inputs(hours, funding, digests, outage_digest, missing)


def build_development_features(inputs: Inputs) -> dict[str, dict[datetime, dict[str, float | int | None]]]:
    """Build the v2 table in one pass over an already scoped input slice."""
    if (any(hour.decision_utc > HOLDOUT_START for hours in inputs.hours.values() for hour in hours)
            or any(event.settlement_time > HOLDOUT_START for events in inputs.funding.values() for event in events)):
        raise ValueError("Feature inputs exceed the development wall")
    rows = build_features(inputs, schema_version=2)
    return {inst: {stamp: row for stamp, row in values.items() if stamp < HOLDOUT_START}
            for inst, values in rows.items()}


def features_at(inputs: Inputs, *, decision_utc: datetime) -> dict[str, dict[str, float | int | None]]:
    """Compute a decision row with only closed bars and prior funding available."""
    if not TRAIN_START < decision_utc < HOLDOUT_START:
        raise ValueError("Decision is outside training and development history")
    history = replace(
        inputs,
        hours={
            inst: tuple(hour for hour in inputs.hours[inst] if hour.decision_utc <= decision_utc)
            for inst in INSTRUMENTS
        },
        funding={
            inst: tuple(event for event in inputs.funding[inst] if event.settlement_time < decision_utc)
            for inst in INSTRUMENTS
        },
    )
    rows = build_features(history, decision_utc=decision_utc, schema_version=2)
    return {inst: rows[inst][decision_utc] for inst in INSTRUMENTS}
