"""Verify the approved dataset before decoding model inputs."""

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from okx_lab.signal_dataset.dataset import SCHEMA
from okx_lab.signal_dataset.features import FEATURE_ALLOWLIST
from okx_lab.signal_dataset.inputs import HOUR, INSTRUMENTS

from .splits import CLASS_NAMES

MANIFEST_SHA256 = "66b6db4b4b30a0f369bd009b858cf6d2cdd86c09db421d0411db1c9238802f86"
PARQUET_SHA256 = "42593c9460587f3d8e5e4ed4abd12e5316589d796d0b6f6ebf63c99458bfeb69"


@dataclass(frozen=True)
class ModelDataset:
    manifest: dict
    manifest_sha256: str
    rows: list[dict]


def load_dataset(directory: Path, *, manifest_sha256: str = MANIFEST_SHA256,
                 parquet_sha256: str = PARQUET_SHA256) -> ModelDataset:
    raw = (directory / "manifest.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != manifest_sha256:
        raise ValueError("Dataset manifest SHA-256 mismatch")
    manifest = json.loads(raw)
    if (manifest["dataset_file_sha256"] != parquet_sha256
            or manifest["schema_version"] != 1 or manifest["horizon_hours"] != 1
            or manifest["source_snapshot_id"] != "stage-0-first"
            or tuple(manifest["feature_allowlist"]) != FEATURE_ALLOWLIST
            or manifest["costs"] != {"version": 1, "round_trip_cost_bp": 14,
                                     "taker_fee_bp_per_fill": 5, "adverse_slippage_bp_per_fill": 2}):
        raise ValueError("Dataset manifest disagrees with the approved contract")
    parquet = (directory / "dataset.parquet").read_bytes()
    if hashlib.sha256(parquet).hexdigest() != parquet_sha256:
        raise ValueError("Dataset Parquet SHA-256 mismatch")
    table = pq.read_table(pa.BufferReader(parquet))
    if table.schema != SCHEMA or table.num_rows != manifest["row_count"]:
        raise ValueError("Invalid dataset schema or row count")
    rows = table.to_pylist()
    validate_rows(rows)
    return ModelDataset(manifest, manifest_sha256, sorted(rows, key=lambda r: (r["inst_id"], r["decision_utc"])))


def validate_rows(rows: list[dict]) -> None:
    seen = set()
    for row in rows:
        inst, decision = row["inst_id"], row["decision_utc"]
        if (inst not in INSTRUMENTS or decision is None or row["bar_open_utc"] is None
                or decision.minute or decision.second or decision.microsecond
                or decision != row["bar_open_utc"] + HOUR or row["label_end_utc"] != decision + HOUR):
            raise ValueError(f"Invalid instrument or hourly alignment: {inst}, {decision}")
        key = inst, decision
        if key in seen:
            raise ValueError(f"Duplicate decision: {key}")
        seen.add(key)
        status, label, change = row["label_status"], row["label"], row["forward_return"]
        if status == "valid":
            if label not in CLASS_NAMES or change is None or not math.isfinite(change):
                raise ValueError(f"Invalid outcome: {key}")
        elif status not in ("masked", "missing_input", "window_end") or label is not None or change is not None:
            raise ValueError(f"Invalid null outcome: {key}")
        if any(row[name] is not None and not math.isfinite(row[name]) for name in FEATURE_ALLOWLIST):
            raise ValueError(f"Non-finite feature: {key}")
