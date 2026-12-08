import hashlib
import json
from datetime import timedelta

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from okx_lab.direction_model import run
from okx_lab.direction_model.__main__ import DM7_STRATEGY_SPEC_COMMIT, STRATEGY_SPEC_COMMIT
from okx_lab.direction_model.inputs import load_dataset
from okx_lab.direction_model.splits import CLASS_NAMES, DEV_START, HOLDOUT_START
from okx_lab.signal_dataset.dataset import SCHEMA, SCHEMA_V2
from okx_lab.signal_dataset.features import FEATURE_ALLOWLIST, FEATURE_ALLOWLIST_V2
from okx_lab.signal_dataset.inputs import HOUR, INSTRUMENTS


@pytest.fixture
def dataset(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    rows = []
    training = [DEV_START - timedelta(hours=100-i) for i in range(36)]
    dates = training + [DEV_START, HOLDOUT_START, HOLDOUT_START.replace(month=10)]
    for inst in INSTRUMENTS:
        for idx, time in enumerate(dates):
            rows.append({**dict.fromkeys(FEATURE_ALLOWLIST, float(idx % 3)),
                         "inst_id": inst, "bar_open_utc": time-HOUR, "decision_utc": time,
                         "label_end_utc": time+HOUR, "label": CLASS_NAMES[idx % 3],
                         "label_status": "valid", "forward_return": 0.0})
    parquet = source / "dataset.parquet"
    pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMA), parquet)
    parquet_hash = hashlib.sha256(parquet.read_bytes()).hexdigest()
    manifest = {"schema_version": 1, "horizon_hours": 1, "source_snapshot_id": "stage-0-first",
                "costs": {"version": 1, "round_trip_cost_bp": 14, "taker_fee_bp_per_fill": 5,
                          "adverse_slippage_bp_per_fill": 2},
                "feature_allowlist": FEATURE_ALLOWLIST, "dataset_file_sha256": parquet_hash,
                "row_count": len(rows), "input_file_sha256": {}, "outage_list_canonical_sha256": "fixture"}
    payload = json.dumps(manifest).encode()
    (source / "manifest.json").write_bytes(payload)
    return load_dataset(source, manifest_sha256=hashlib.sha256(payload).hexdigest(), parquet_sha256=parquet_hash)


def test_run_exports_outcomes_only_in_development_and_replays(dataset, tmp_path):
    output, replay = tmp_path / "run", tmp_path / "replay"
    run.publish_run(dataset, output, "fixture-code", "fixture-strategy")
    run.publish_run(dataset, replay, "fixture-code", "fixture-strategy")
    dev = pq.read_table(output / "development.parquet")
    holdout = pq.read_table(output / "holdout.parquet")
    assert dev.num_rows == 2 and holdout.num_rows == 4
    assert {"label", "label_status", "forward_return"}.isdisjoint(holdout.column_names)
    assert set(holdout.column_names) == {
        "inst_id", "bar_open_utc", "decision_utc", "label_end_utc", "fold_start_utc",
        "p_short", "p_no_trade", "p_long", "decision", "abstention_reason",
    }
    assert {"label", "label_status", "forward_return"} <= set(dev.column_names)
    report = json.loads((output / "development_diagnostics.json").read_bytes())
    assert set(report) == {"phase", "swaps", "informational_threshold_count"}
    assert report["phase"] == "development"
    assert all(swap["primary"]["rows"] == 1 for swap in report["swaps"].values())
    for name in ("manifest.json", "development.parquet", "holdout.parquet", "development_diagnostics.json"):
        assert (output / name).read_bytes() == (replay / name).read_bytes()
    manifest = json.loads((output / "manifest.json").read_bytes())
    assert manifest["strategy_evaluation_spec_commit"] == "fixture-strategy"
    assert manifest["prediction_files"]["holdout"]["file_sha256"] == hashlib.sha256(
        (output / "holdout.parquet").read_bytes()).hexdigest()
    first = [f for f in manifest["fits"] if f["inst_id"] == INSTRUMENTS[0] and f["phase"] == "holdout"]
    assert first[1]["training_rows"] == first[0]["training_rows"] + 1
    assert all("training_class_counts" not in fit for fit in first)
    with pytest.raises(FileExistsError):
        run.publish_run(dataset, output, "fixture-code", "fixture-strategy")


def test_failed_run_does_not_publish_and_can_retry(dataset, tmp_path, monkeypatch):
    output = tmp_path / "run"
    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt("fixture")
    with monkeypatch.context() as patch:
        patch.setattr(run, "fit_fold", interrupt)
        with pytest.raises(KeyboardInterrupt):
            run.publish_run(dataset, output, "fixture-code", "fixture-strategy")
    assert not output.exists()
    assert len(list(tmp_path.glob("run.failed-*.json"))) == 1
    run.publish_run(dataset, output, "fixture-code", "fixture-strategy")
    assert (output / "manifest.json").is_file()


@pytest.mark.parametrize(("horizon", "expected_excluded"), [(4, 1), (8, 2)])
def test_multi_horizon_run_records_horizon_and_excludes_boundary_rows_in_diagnostics(tmp_path, horizon, expected_excluded):
    assert STRATEGY_SPEC_COMMIT == "bc57ca0804dbd4d87b4f0105a864b01227e46aaa"
    source = tmp_path / f"source-{horizon}h"
    source.mkdir()
    step = timedelta(hours=1)
    training = [DEV_START - timedelta(hours=120 - i) for i in range(36)]
    dev_dates = [DEV_START, HOLDOUT_START - timedelta(hours=5), HOLDOUT_START - timedelta(hours=1)]
    holdout_dates = [HOLDOUT_START, HOLDOUT_START.replace(month=10)]
    dates = training + dev_dates + holdout_dates
    rows = []
    for inst in INSTRUMENTS:
        for idx, time in enumerate(dates):
            rows.append({
                **dict.fromkeys(FEATURE_ALLOWLIST, float(idx % 3)),
                "inst_id": inst,
                "bar_open_utc": time - step,
                "decision_utc": time,
                "label_end_utc": time + timedelta(hours=horizon),
                "label": CLASS_NAMES[idx % 3],
                "label_status": "valid",
                "forward_return": 0.0,
            })
    parquet = source / "dataset.parquet"
    pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMA), parquet)
    p_hash = hashlib.sha256(parquet.read_bytes()).hexdigest()
    manifest = {
        "schema_version": 1, "horizon_hours": horizon, "source_snapshot_id": "stage-0-first",
        "costs": {"version": 1, "round_trip_cost_bp": 14, "taker_fee_bp_per_fill": 5,
                  "adverse_slippage_bp_per_fill": 2},
        "feature_allowlist": FEATURE_ALLOWLIST, "dataset_file_sha256": p_hash,
        "row_count": len(rows), "input_file_sha256": {}, "outage_list_canonical_sha256": "fixture",
    }
    payload = json.dumps(manifest).encode()
    (source / "manifest.json").write_bytes(payload)
    loaded = load_dataset(source, manifest_sha256=hashlib.sha256(payload).hexdigest(), parquet_sha256=p_hash)
    out = tmp_path / f"run-{horizon}h"
    run.publish_run(loaded, out, "fixture-code", STRATEGY_SPEC_COMMIT)
    out_manifest = json.loads((out / "manifest.json").read_bytes())
    assert out_manifest["horizon_hours"] == horizon
    assert out_manifest["strategy_evaluation_spec_commit"] == STRATEGY_SPEC_COMMIT
    holdout = pq.read_table(out / "holdout.parquet")
    assert {"label", "label_status", "forward_return"}.isdisjoint(holdout.column_names)
    diag = json.loads((out / "development_diagnostics.json").read_bytes())
    for inst in INSTRUMENTS:
        primary = diag["swaps"][inst]["primary"]
        assert primary["rows"] == 3
        assert primary["excluded_boundary_rows"] == expected_excluded
        assert primary["scored_rows"] == 3 - expected_excluded


def test_v2_run_exports_label_free_holdout_preserves_23_feature_order_and_suppresses_diagnostics(
    tmp_path, monkeypatch
):
    assert DM7_STRATEGY_SPEC_COMMIT == "a7a36cf2be467ec031514c0340516ac372d56eec"
    source = tmp_path / "source-v2-4h"
    source.mkdir()
    training = [DEV_START - timedelta(hours=120 - i) for i in range(36)]
    dates = training + [DEV_START, HOLDOUT_START, HOLDOUT_START.replace(month=10)]
    rows = []
    for inst in INSTRUMENTS:
        for idx, time in enumerate(dates):
            feat_vals = {name: float(idx % 3) for name in FEATURE_ALLOWLIST_V2}
            feat_vals["hour_of_day_utc"] = time.hour
            feat_vals["day_of_week_utc"] = time.weekday()
            rows.append({
                **feat_vals,
                "inst_id": inst,
                "bar_open_utc": time - HOUR,
                "decision_utc": time,
                "label_end_utc": time + 4 * HOUR,
                "label": CLASS_NAMES[idx % 3],
                "label_status": "valid",
                "forward_return": 0.0,
            })
    parquet = source / "dataset.parquet"
    pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMA_V2), parquet)
    p_hash = hashlib.sha256(parquet.read_bytes()).hexdigest()
    manifest = {
        "schema_version": 2,
        "horizon_hours": 4,
        "source_snapshot_id": "stage-0-first",
        "costs": {
            "version": 1,
            "round_trip_cost_bp": 14,
            "taker_fee_bp_per_fill": 5,
            "adverse_slippage_bp_per_fill": 2,
        },
        "feature_allowlist": list(FEATURE_ALLOWLIST_V2),
        "dataset_file_sha256": p_hash,
        "row_count": len(rows),
        "input_file_sha256": {},
        "outage_list_canonical_sha256": "fixture",
    }
    payload = json.dumps(manifest).encode()
    (source / "manifest.json").write_bytes(payload)
    loaded = load_dataset(source, manifest_sha256=hashlib.sha256(payload).hexdigest(), parquet_sha256=p_hash)

    # Anti-snooping guard: v2 runs must never invoke score_development
    def forbid_score_development(*_args, **_kwargs):
        raise AssertionError("score_development must not run on Schema Version 2 predictions")

    monkeypatch.setattr(run, "score_development", forbid_score_development)

    out, replay = tmp_path / "run-v2", tmp_path / "run-v2-replay"
    run.publish_run(loaded, out, "fixture-code", DM7_STRATEGY_SPEC_COMMIT)
    run.publish_run(loaded, replay, "fixture-code", DM7_STRATEGY_SPEC_COMMIT)

    assert not (out / "development_diagnostics.json").exists()
    assert not (replay / "development_diagnostics.json").exists()
    for name in ("manifest.json", "development.parquet", "holdout.parquet"):
        assert (out / name).read_bytes() == (replay / name).read_bytes()

    holdout = pq.read_table(out / "holdout.parquet")
    assert {"label", "label_status", "forward_return"}.isdisjoint(holdout.column_names)
    assert tuple(holdout.column_names) == (
        "inst_id",
        "bar_open_utc",
        "decision_utc",
        "label_end_utc",
        "fold_start_utc",
        "p_short",
        "p_no_trade",
        "p_long",
        "decision",
        "abstention_reason",
    )
    out_manifest = json.loads((out / "manifest.json").read_bytes())
    assert out_manifest["dataset_schema_version"] == 2
    assert tuple(out_manifest["feature_order"]) == FEATURE_ALLOWLIST_V2
    assert out_manifest["horizon_hours"] == 4
    assert out_manifest["strategy_evaluation_spec_commit"] == DM7_STRATEGY_SPEC_COMMIT
    assert out_manifest["development_diagnostics"] is None
    assert out_manifest["configured_params"]["random_seed"] == 20261206
