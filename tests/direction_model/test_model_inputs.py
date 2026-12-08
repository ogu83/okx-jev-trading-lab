import hashlib
import json
from datetime import UTC, datetime

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from okx_lab.direction_model.inputs import APPROVED_DATASETS, APPROVED_DATASETS_V2, load_dataset
from okx_lab.signal_dataset.dataset import SCHEMA, SCHEMA_V2
from okx_lab.signal_dataset.features import FEATURE_ALLOWLIST, FEATURE_ALLOWLIST_V2
from okx_lab.signal_dataset.inputs import HOUR, INSTRUMENTS


def test_integrity_checks_precede_parquet_decode(tmp_path):
    source = tmp_path / "dataset.parquet"
    source.write_bytes(b"bad")
    manifest = {
        "dataset_file_sha256": hashlib.sha256(b"expected").hexdigest(),
        "schema_version": 1, "horizon_hours": 1, "source_snapshot_id": "stage-0-first",
        "feature_allowlist": list(FEATURE_ALLOWLIST),
        "costs": {"version": 1, "taker_fee_bp_per_fill": 5, "adverse_slippage_bp_per_fill": 2,
                  "round_trip_cost_bp": 14},
    }
    payload = json.dumps(manifest).encode()
    (tmp_path / "manifest.json").write_bytes(payload)
    with pytest.raises(ValueError, match="manifest SHA-256"):
        load_dataset(tmp_path)
    with pytest.raises(ValueError, match="Parquet SHA-256"):
        load_dataset(tmp_path, manifest_sha256=hashlib.sha256(payload).hexdigest(),
                     parquet_sha256=manifest["dataset_file_sha256"])


def _write_synthetic_dataset(directory, *, horizon_hours, label_offset_hours=None):
    offset = horizon_hours if label_offset_hours is None else label_offset_hours
    stamp = datetime(2024, 3, 1, 1, tzinfo=UTC)
    rows = [
        {
            **dict.fromkeys(FEATURE_ALLOWLIST, 0.0),
            "inst_id": inst,
            "bar_open_utc": stamp - HOUR,
            "decision_utc": stamp,
            "label_end_utc": stamp + offset * HOUR,
            "label_status": "valid",
            "label": "long",
            "forward_return": 0.01,
        }
        for inst in INSTRUMENTS
    ]
    parquet = directory / "dataset.parquet"
    pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMA), parquet)
    p_hash = hashlib.sha256(parquet.read_bytes()).hexdigest()
    manifest = {
        "dataset_file_sha256": p_hash,
        "schema_version": 1,
        "horizon_hours": horizon_hours,
        "source_snapshot_id": "stage-0-first",
        "feature_allowlist": list(FEATURE_ALLOWLIST),
        "costs": {"version": 1, "taker_fee_bp_per_fill": 5, "adverse_slippage_bp_per_fill": 2,
                  "round_trip_cost_bp": 14},
        "row_count": len(rows),
    }
    payload = json.dumps(manifest).encode()
    (directory / "manifest.json").write_bytes(payload)
    return hashlib.sha256(payload).hexdigest(), p_hash


def test_pinned_three_horizon_registry_and_alignment_checks(tmp_path):
    assert set(APPROVED_DATASETS) == {1, 4, 8}
    assert APPROVED_DATASETS[1]["manifest_sha256"] == "66b6db4b4b30a0f369bd009b858cf6d2cdd86c09db421d0411db1c9238802f86"
    assert APPROVED_DATASETS[1]["parquet_sha256"] == "42593c9460587f3d8e5e4ed4abd12e5316589d796d0b6f6ebf63c99458bfeb69"
    assert APPROVED_DATASETS[4]["manifest_sha256"] == "5e1fa834e41dd90889be376ef5d92f6233c1f688bb09265d7851dfce6808787c"
    assert APPROVED_DATASETS[4]["parquet_sha256"] == "133392aa7a6bd20dbdcbb8bec91f63cdb35ddeec375a02bd95757e84f05fa658"
    assert APPROVED_DATASETS[8]["manifest_sha256"] == "c016288e9d6ed38779f566b0bb23260ec489f9f2ac708f74ce71997dd1ef9219"
    assert APPROVED_DATASETS[8]["parquet_sha256"] == "4175068d36ba4763f31071b392b4c48142ca55b50f68fd5d614e4a72d302a448"

    for horizon in (1, 4, 8):
        sub = tmp_path / f"ok-{horizon}h"
        sub.mkdir()
        m_hash, p_hash = _write_synthetic_dataset(sub, horizon_hours=horizon)
        loaded = load_dataset(sub, manifest_sha256=m_hash, parquet_sha256=p_hash)
        assert loaded.manifest["horizon_hours"] == horizon
        with pytest.raises(ValueError, match="manifest SHA-256"):
            load_dataset(sub)

    for bad_horizon in (0, 2, 3, 6, 12, True):
        sub = tmp_path / f"bad-{bad_horizon}"
        sub.mkdir()
        m_hash, p_hash = _write_synthetic_dataset(sub, horizon_hours=bad_horizon, label_offset_hours=1)
        with pytest.raises(ValueError, match="approved contract"):
            load_dataset(sub, manifest_sha256=m_hash, parquet_sha256=p_hash)

    mismatch = tmp_path / "bad-offset"
    mismatch.mkdir()
    m_hash, p_hash = _write_synthetic_dataset(mismatch, horizon_hours=4, label_offset_hours=1)
    with pytest.raises(ValueError, match="hourly alignment"):
        load_dataset(mismatch, manifest_sha256=m_hash, parquet_sha256=p_hash)


def _write_synthetic_v2_dataset(
    directory,
    *,
    horizon_hours,
    feature_allowlist=FEATURE_ALLOWLIST_V2,
    schema=SCHEMA_V2,
    feature_override=None,
):
    stamp = datetime(2024, 3, 1, 1, tzinfo=UTC)
    base_features = {name: float(idx) for idx, name in enumerate(FEATURE_ALLOWLIST_V2)}
    base_features["hour_of_day_utc"] = 1
    base_features["day_of_week_utc"] = 4
    if feature_override:
        base_features.update(feature_override)
    rows = [
        {
            **base_features,
            "inst_id": inst,
            "bar_open_utc": stamp - HOUR,
            "decision_utc": stamp,
            "label_end_utc": stamp + horizon_hours * HOUR,
            "label_status": "valid",
            "label": "long",
            "forward_return": 0.01,
        }
        for inst in INSTRUMENTS
    ]
    parquet = directory / "dataset.parquet"
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), parquet)
    p_hash = hashlib.sha256(parquet.read_bytes()).hexdigest()
    manifest = {
        "dataset_file_sha256": p_hash,
        "schema_version": 2,
        "horizon_hours": horizon_hours,
        "source_snapshot_id": "stage-0-first",
        "feature_allowlist": list(feature_allowlist),
        "costs": {
            "version": 1,
            "taker_fee_bp_per_fill": 5,
            "adverse_slippage_bp_per_fill": 2,
            "round_trip_cost_bp": 14,
        },
        "row_count": len(rows),
    }
    payload = json.dumps(manifest).encode()
    (directory / "manifest.json").write_bytes(payload)
    return hashlib.sha256(payload).hexdigest(), p_hash


def test_pinned_v2_registry_validates_digests_and_rejects_tampering_or_wrong_feature_order(tmp_path):
    assert set(APPROVED_DATASETS_V2) == {1, 4, 8}
    assert APPROVED_DATASETS_V2[1]["relative_dir"] == "runs/stage-1/signal-dataset-v2-1h"
    assert APPROVED_DATASETS_V2[1]["manifest_sha256"] == "4d55edb43633ff2bdb9a60926100b85b90952541ad3d20b7f897b95f926ee5c8"
    assert APPROVED_DATASETS_V2[1]["parquet_sha256"] == "b4fc0cfea52d34fc7c5e345061bdfcd556b3d35c28d8ef4084137cfd928e6716"
    assert APPROVED_DATASETS_V2[4]["relative_dir"] == "runs/stage-1/signal-dataset-v2-4h"
    assert APPROVED_DATASETS_V2[4]["manifest_sha256"] == "e8d0de5796630c428478612561ca7148a9b30f4de85f71f8c251ff50c712e4bc"
    assert APPROVED_DATASETS_V2[4]["parquet_sha256"] == "53200245c44ff9e14e0dbd8da9bb3bb9b14635f03fde20265b58455dc3edd39a"
    assert APPROVED_DATASETS_V2[8]["relative_dir"] == "runs/stage-1/signal-dataset-v2-8h"
    assert APPROVED_DATASETS_V2[8]["manifest_sha256"] == "1158eed63d79882ace2bbe6d57188ca82ff6d0db093e6a8bb2de93bdcfe9fe4c"
    assert APPROVED_DATASETS_V2[8]["parquet_sha256"] == "4af862520b3c0e3e924c226f677a013c9ba740f6ae52c5ca7792c9007be03505"

    for horizon in (1, 4, 8):
        sub = tmp_path / f"v2-ok-{horizon}h"
        sub.mkdir()
        m_hash, p_hash = _write_synthetic_v2_dataset(
            sub,
            horizon_hours=horizon,
            feature_override={"funding_rate_zscore_21": None},
        )
        loaded = load_dataset(sub, manifest_sha256=m_hash, parquet_sha256=p_hash)
        assert loaded.manifest["schema_version"] == 2
        assert loaded.manifest["horizon_hours"] == horizon
        assert tuple(loaded.manifest["feature_allowlist"]) == FEATURE_ALLOWLIST_V2
        # Unpinned synthetic manifest must be rejected by default pinned lookup
        with pytest.raises(ValueError, match="manifest SHA-256"):
            load_dataset(sub)
        # Tampered Parquet bytes must be rejected
        (sub / "dataset.parquet").write_bytes(b"tampered")
        with pytest.raises(ValueError, match="Parquet SHA-256"):
            load_dataset(sub, manifest_sha256=m_hash, parquet_sha256=p_hash)

    # Reject swapped feature order in v2 manifest
    reordered = list(FEATURE_ALLOWLIST_V2)
    reordered[12], reordered[13] = reordered[13], reordered[12]
    bad_order = tmp_path / "v2-bad-order"
    bad_order.mkdir()
    m_hash, p_hash = _write_synthetic_v2_dataset(
        bad_order, horizon_hours=1, feature_allowlist=reordered
    )
    with pytest.raises(ValueError, match="approved contract"):
        load_dataset(bad_order, manifest_sha256=m_hash, parquet_sha256=p_hash)

    # Reject non-finite float value in a v2-only feature column
    bad_inf = tmp_path / "v2-bad-inf"
    bad_inf.mkdir()
    m_hash, p_hash = _write_synthetic_v2_dataset(
        bad_inf, horizon_hours=1, feature_override={"return_168h": float("inf")}
    )
    with pytest.raises(ValueError, match="Non-finite feature"):
        load_dataset(bad_inf, manifest_sha256=m_hash, parquet_sha256=p_hash)
