"""Assemble and publish the versioned signal dataset offline."""

import hashlib
import json
import socket
from collections import Counter
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

import pyarrow as pa
import pyarrow.parquet as pq

from .features import (
    APPROVED_SCHEMA_VERSIONS,
    FEATURE_ALLOWLIST,
    FEATURE_ALLOWLIST_V2,
    build_features,
    feature_allowlist_for_version,
)
from .inputs import SNAPSHOT_ID, Inputs, load_snapshot
from .labels import LABEL_COSTS, build_labels

SCHEMA_VERSION = 1
APPROVED_HORIZONS = (1, 4, 8)
CALENDAR = ("hour_of_day_utc", "day_of_week_utc")
LOOKBACK_HOURS = {
    "return_1h": 1, "return_4h": 4, "return_24h": 24, "range_fraction_1h": 0,
    "realized_volatility_24h": 24, "volume_ratio_24h": 24, "range_ratio_24h": 24,
    "other_swap_return_1h": 1, "other_swap_return_24h": 24,
    "hour_of_day_utc": 0, "day_of_week_utc": 0, "last_realized_funding_rate": None,
}
LOOKBACK_HOURS_V2 = {
    **LOOKBACK_HOURS,
    "funding_rate_mean_3": None,
    "funding_rate_mean_21": None,
    "funding_rate_change_1": None,
    "funding_rate_zscore_21": None,
    "return_72h": 72,
    "return_168h": 168,
    "close_position_168h": 167,
    "realized_volatility_168h": 168,
    "volatility_ratio_24h_168h": 168,
    "other_swap_return_4h": 4,
    "return_spread_24h": 24,
}
FUNDING_LOOKBACK_SETTLEMENTS_V2 = {
    "last_realized_funding_rate": 1,
    "funding_rate_mean_3": 3,
    "funding_rate_mean_21": 21,
    "funding_rate_change_1": 2,
    "funding_rate_zscore_21": 21,
}
TIMESTAMP = pa.timestamp("ms", tz="UTC")


def _make_schema(allowlist: tuple[str, ...]) -> pa.Schema:
    return pa.schema([
        ("inst_id", pa.string()), ("bar_open_utc", TIMESTAMP), ("decision_utc", TIMESTAMP),
        *((name, pa.int8() if name in CALENDAR else pa.float64()) for name in allowlist),
        ("label_end_utc", TIMESTAMP), ("label_status", pa.string()), ("label", pa.string()),
        ("forward_return", pa.float64()),
    ])


SCHEMA = _make_schema(FEATURE_ALLOWLIST)
SCHEMA_V2 = _make_schema(FEATURE_ALLOWLIST_V2)


def schema_for_version(schema_version: int) -> pa.Schema:
    feature_allowlist_for_version(schema_version)
    return SCHEMA if schema_version == 1 else SCHEMA_V2


def assemble_table(inputs: Inputs, horizon_hours: int, *, schema_version: int = 1) -> pa.Table:
    schema = schema_for_version(schema_version)
    features = build_features(inputs, schema_version=schema_version)
    rows = []
    for inst, hours in sorted(inputs.hours.items()):
        labels = build_labels(hours, horizon_hours, max(hour.decision_utc for hour in hours))
        for hour in sorted(hours, key=lambda row: row.bar_open_utc):
            target = labels[hour.bar_open_utc]
            rows.append({
                "inst_id": inst,
                "bar_open_utc": hour.bar_open_utc,
                "decision_utc": hour.decision_utc,
                **features[inst][hour.decision_utc],
                "label_end_utc": target.label_end_utc,
                "label_status": target.status,
                "label": target.label,
                "forward_return": float(target.forward_return) if target.forward_return is not None else None,
            })
    return pa.Table.from_pylist(rows, schema=schema)


@contextmanager
def block_network():
    def deny(*_args, **_kwargs):
        raise RuntimeError("Network access is prohibited during offline dataset builds")

    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex
    original_create = socket.create_connection
    socket.socket.connect = deny
    socket.socket.connect_ex = deny
    socket.create_connection = deny
    try:
        yield
    finally:
        socket.socket.connect = original_connect
        socket.socket.connect_ex = original_connect_ex
        socket.create_connection = original_create


def publish_dataset(
    snapshot: Path, horizon_hours: int, output: Path, *, schema_version: int = SCHEMA_VERSION
) -> Path:
    if type(horizon_hours) is not int or horizon_hours not in APPROVED_HORIZONS:
        raise ValueError(f"Approved Stage 1 dataset horizons are {APPROVED_HORIZONS}")
    allowlist = feature_allowlist_for_version(schema_version)
    lookbacks = LOOKBACK_HOURS if schema_version == 1 else LOOKBACK_HOURS_V2
    if output.resolve().is_relative_to(snapshot.resolve()):
        raise ValueError("Dataset output must be outside the source snapshot")
    if output.exists():
        raise FileExistsError(f"Dataset output already exists: {output}")
    with block_network():
        inputs = load_snapshot(snapshot)
        table = assemble_table(inputs, horizon_hours, schema_version=schema_version)
        counts = {}
        for inst in sorted(inputs.hours):
            rows = table.filter(pa.compute.equal(table["inst_id"], inst))
            labels = Counter(rows["label"].to_pylist())
            statuses = Counter(rows["label_status"].to_pylist())
            counts[inst] = {
                "classes": {name: labels[name] for name in ("long", "short", "no_trade")},
                "statuses": {name: statuses[name] for name in ("valid", "masked", "missing_input", "window_end")},
            }
        output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=output.parent, prefix=".dataset-") as staging:
            directory = Path(staging)
            parquet = directory / "dataset.parquet"
            pq.write_table(table, parquet, compression="zstd")
            manifest = {
                "schema_version": schema_version, "source_snapshot_id": SNAPSHOT_ID,
                "input_file_sha256": inputs.input_file_sha256,
                "outage_list_canonical_sha256": inputs.outage_list_canonical_sha256,
                "feature_allowlist": allowlist, "lookback_hours": lookbacks,
                "funding_availability": "actual settlement_time strictly before decision_utc",
                "decision_time": "bar_open_utc + 1 hour", "horizon_hours": horizon_hours,
                "label_end_time": "decision_utc + horizon_hours",
                "label_rule": "Close-to-close simple return, inclusive no-trade band, funding excluded",
                "costs": {**asdict(LABEL_COSTS), "round_trip_cost_bp": LABEL_COSTS.round_trip_cost_bp},
                "null_label_reasons": ["masked", "missing_input", "window_end"],
                "missing_quote_hours": {inst: [hour.isoformat() for hour in times]
                                        for inst, times in inputs.missing_quote_hours.items()},
                "row_count": table.num_rows, "informational_label_counts": counts,
                "dataset_file_sha256": hashlib.sha256(parquet.read_bytes()).hexdigest(),
            }
            if schema_version == 2:
                manifest["funding_lookback_settlements"] = FUNDING_LOOKBACK_SETTLEMENTS_V2
            (directory / "manifest.json").write_bytes((json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode())
            directory.rename(output)
    return output / "manifest.json"
