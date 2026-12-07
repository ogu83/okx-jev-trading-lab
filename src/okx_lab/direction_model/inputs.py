"""Verify the approved dataset before decoding model inputs."""

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

import pyarrow as pa
import pyarrow.parquet as pq

from okx_lab.signal_dataset.dataset import SCHEMA
from okx_lab.signal_dataset.features import FEATURE_ALLOWLIST
from okx_lab.signal_dataset.inputs import HOUR, INSTRUMENTS

from .splits import CLASS_NAMES

APPROVED_DATASETS = MappingProxyType({
    1: MappingProxyType({
        "relative_dir": "runs/stage-1/signal-dataset",
        "manifest_sha256": "66b6db4b4b30a0f369bd009b858cf6d2cdd86c09db421d0411db1c9238802f86",
        "parquet_sha256": "42593c9460587f3d8e5e4ed4abd12e5316589d796d0b6f6ebf63c99458bfeb69",
    }),
    4: MappingProxyType({
        "relative_dir": "runs/stage-1/signal-dataset-4h",
        "manifest_sha256": "5e1fa834e41dd90889be376ef5d92f6233c1f688bb09265d7851dfce6808787c",
        "parquet_sha256": "133392aa7a6bd20dbdcbb8bec91f63cdb35ddeec375a02bd95757e84f05fa658",
    }),
    8: MappingProxyType({
        "relative_dir": "runs/stage-1/signal-dataset-8h",
        "manifest_sha256": "c016288e9d6ed38779f566b0bb23260ec489f9f2ac708f74ce71997dd1ef9219",
        "parquet_sha256": "4175068d36ba4763f31071b392b4c48142ca55b50f68fd5d614e4a72d302a448",
    }),
})
MANIFEST_SHA256 = APPROVED_DATASETS[1]["manifest_sha256"]
PARQUET_SHA256 = APPROVED_DATASETS[1]["parquet_sha256"]


@dataclass(frozen=True)
class ModelDataset:
    manifest: dict
    manifest_sha256: str
    rows: list[dict]


def load_dataset(directory: Path, *, manifest_sha256: str | None = None,
                 parquet_sha256: str | None = None) -> ModelDataset:
    raw = (directory / "manifest.json").read_bytes()
    actual_manifest_sha = hashlib.sha256(raw).hexdigest()
    if manifest_sha256 is None and parquet_sha256 is None:
        by_manifest = {entry["manifest_sha256"]: (h, entry) for h, entry in APPROVED_DATASETS.items()}
        if actual_manifest_sha not in by_manifest:
            raise ValueError("Dataset manifest SHA-256 mismatch")
        expected_horizon, pinned = by_manifest[actual_manifest_sha]
        expected_parquet_sha = pinned["parquet_sha256"]
    else:
        if manifest_sha256 is None or parquet_sha256 is None:
            raise ValueError("Both manifest_sha256 and parquet_sha256 are required for custom dataset overrides")
        if actual_manifest_sha != manifest_sha256:
            raise ValueError("Dataset manifest SHA-256 mismatch")
        expected_horizon = None
        expected_parquet_sha = parquet_sha256

    manifest = json.loads(raw)
    horizon = manifest.get("horizon_hours")
    if (type(horizon) is not int or horizon not in APPROVED_DATASETS
            or (expected_horizon is not None and horizon != expected_horizon)
            or manifest.get("dataset_file_sha256") != expected_parquet_sha
            or manifest.get("schema_version") != 1
            or manifest.get("source_snapshot_id") != "stage-0-first"
            or tuple(manifest.get("feature_allowlist", ())) != FEATURE_ALLOWLIST
            or manifest.get("costs") != {"version": 1, "round_trip_cost_bp": 14,
                                         "taker_fee_bp_per_fill": 5, "adverse_slippage_bp_per_fill": 2}):
        raise ValueError("Dataset manifest disagrees with the approved contract")
    parquet = (directory / "dataset.parquet").read_bytes()
    if hashlib.sha256(parquet).hexdigest() != expected_parquet_sha:
        raise ValueError("Dataset Parquet SHA-256 mismatch")
    table = pq.read_table(pa.BufferReader(parquet))
    if table.schema != SCHEMA or table.num_rows != manifest["row_count"]:
        raise ValueError("Invalid dataset schema or row count")
    rows = table.to_pylist()
    validate_rows(rows, horizon_hours=horizon)
    return ModelDataset(manifest, actual_manifest_sha, sorted(rows, key=lambda r: (r["inst_id"], r["decision_utc"])))


def validate_rows(rows: list[dict], *, horizon_hours: int = 1) -> None:
    if type(horizon_hours) is not int or horizon_hours not in APPROVED_DATASETS:
        raise ValueError(f"Unsupported label horizon: {horizon_hours}")
    seen = set()
    for row in rows:
        inst, decision = row["inst_id"], row["decision_utc"]
        if (inst not in INSTRUMENTS or decision is None or row["bar_open_utc"] is None
                or decision.minute or decision.second or decision.microsecond
                or decision != row["bar_open_utc"] + HOUR
                or row["label_end_utc"] != decision + horizon_hours * HOUR):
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
