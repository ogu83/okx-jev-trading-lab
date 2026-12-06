import hashlib
import json

import pytest

from okx_lab.direction_model.inputs import load_dataset
from okx_lab.signal_dataset.features import FEATURE_ALLOWLIST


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
