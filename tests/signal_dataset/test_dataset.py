import hashlib
import json
import os
import socket
from dataclasses import replace
from pathlib import Path
from random import Random

import pyarrow.parquet as pq
import pytest

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from okx_lab.signal_dataset.dataset import (
    APPROVED_HORIZONS,
    APPROVED_SCHEMA_VERSIONS,
    SCHEMA,
    SCHEMA_V2,
    assemble_table,
    block_network,
    publish_dataset,
)
from okx_lab.signal_dataset.features import FEATURE_ALLOWLIST, FEATURE_ALLOWLIST_V2, build_features
from okx_lab.signal_dataset.inputs import Funding, HOUR, INSTRUMENTS, Hour, Inputs, load_snapshot
from okx_lab.signal_dataset.labels import build_labels


def test_table_joins_decisions_to_forward_labels():
    start = datetime(2022, 12, 18, 7, tzinfo=UTC)
    hours = {
        inst: tuple(Hour(inst, start + i * HOUR, masked=i == 1,
                         ohlc=(Decimal(price),) * 4)
                    for i, price in enumerate((100, 200, 100, 101)))
        for inst in INSTRUMENTS
    }
    table = assemble_table(Inputs(hours, dict.fromkeys(INSTRUMENTS, ()), {}, "", {}), 1)
    rows = table.to_pylist()
    assert len(rows) == 8
    for row in rows:
        assert row["decision_utc"] == row["bar_open_utc"] + timedelta(hours=1)
        assert row["label_end_utc"] == row["decision_utc"] + timedelta(hours=1)
    assert rows[0]["label_status"] == "masked" and rows[0]["label"] is None
    assert rows[2]["label_status"] == "valid" and rows[2]["label"] == "long"
    assert rows[3]["label_status"] == "window_end"


def test_features_stay_identical_across_1h_4h_and_8h_tables():
    start = datetime(2022, 12, 18, 0, tzinfo=UTC)
    hours = {
        inst: tuple(
            Hour(inst, start + i * HOUR, masked=(i == 10),
                 ohlc=(Decimal(1000 + i), Decimal(1005 + i), Decimal(998 + i), Decimal(1002 + i)),
                 volume_usdt=Decimal(50_000 + 100 * i))
            for i in range(36)
        )
        for inst in INSTRUMENTS
    }
    inputs = Inputs(hours, dict.fromkeys(INSTRUMENTS, ()), {}, "", dict.fromkeys(INSTRUMENTS, ()))
    tables = {h: assemble_table(inputs, h).to_pylist() for h in (1, 4, 8)}
    key_and_feature_cols = ("inst_id", "bar_open_utc", "decision_utc", *FEATURE_ALLOWLIST)
    baseline = [{col: row[col] for col in key_and_feature_cols} for row in tables[1]]
    for horizon, rows in tables.items():
        assert [{col: row[col] for col in key_and_feature_cols} for row in rows] == baseline
        assert all(row["label_end_utc"] == row["decision_utc"] + timedelta(hours=horizon) for row in rows)
        for inst in INSTRUMENTS:
            inst_rows = [r for r in rows if r["inst_id"] == inst]
            assert sum(r["label_status"] == "window_end" for r in inst_rows) == horizon
            assert sum(r["label_status"] == "masked" for r in inst_rows) == 1 + horizon


@pytest.mark.parametrize("horizon", [0, 2, 3, 6, 12, 24, True])
def test_publish_dataset_rejects_unapproved_horizons(tmp_path: Path, horizon):
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    with pytest.raises(ValueError, match="Approved Stage 1 dataset horizons"):
        publish_dataset(snapshot, horizon, tmp_path / "out")


@pytest.mark.parametrize("schema_version", [0, 3, -1, True, "2"])
def test_publish_dataset_rejects_unapproved_schema_versions(tmp_path: Path, schema_version):
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    with pytest.raises(ValueError, match="Approved Stage 1 dataset schema versions"):
        publish_dataset(snapshot, 1, tmp_path / "out", schema_version=schema_version)


def test_v2_table_preserves_exact_first_12_features_and_labels_against_v1():
    assert APPROVED_SCHEMA_VERSIONS == (1, 2)
    start = datetime(2022, 3, 1, tzinfo=UTC)
    hours = {
        inst: tuple(
            Hour(
                inst,
                start + i * HOUR,
                masked=(i == 90),
                ohlc=(Decimal(1000 + i), Decimal(1006 + i), Decimal(997 + i), Decimal(1002 + (i % 5) * 3)),
                volume_usdt=Decimal(50_000 + 100 * i),
            )
            for i in range(185)
        )
        for inst in INSTRUMENTS
    }
    funding = {
        inst: tuple(
            Funding(start + (8 * k) * HOUR, Decimal("0.0001") * Decimal((k % 7) - 3))
            for k in range(24)
        )
        for inst in INSTRUMENTS
    }
    inputs = Inputs(hours, funding, {}, "", dict.fromkeys(INSTRUMENTS, ()))
    v1_cols = [field.name for field in SCHEMA]
    expected_v2_cols = [
        "inst_id",
        "bar_open_utc",
        "decision_utc",
        *FEATURE_ALLOWLIST_V2,
        "label_end_utc",
        "label_status",
        "label",
        "forward_return",
    ]
    assert [field.name for field in SCHEMA_V2] == expected_v2_cols

    for horizon in (1, 4, 8):
        t_v1 = assemble_table(inputs, horizon, schema_version=1)
        t_v2 = assemble_table(inputs, horizon, schema_version=2)
        assert t_v1.schema == SCHEMA
        assert t_v2.schema == SCHEMA_V2
        assert t_v2.select(v1_cols).equals(t_v1)


def test_offline_build_blocks_socket_connections_and_restores_afterward(tmp_path: Path, monkeypatch):
    assert APPROVED_HORIZONS == (1, 4, 8)
    original_connect = socket.socket.connect
    original_create = socket.create_connection
    with block_network():
        with pytest.raises(RuntimeError, match="Network access is prohibited"):
            socket.create_connection(("127.0.0.1", 80))
        sock = socket.socket()
        try:
            with pytest.raises(RuntimeError, match="Network access is prohibited"):
                sock.connect(("127.0.0.1", 80))
        finally:
            sock.close()
    assert socket.socket.connect is original_connect
    assert socket.create_connection is original_create

    def attempt_network_during_load(_snapshot: Path):
        socket.create_connection(("127.0.0.1", 80))

    monkeypatch.setattr("okx_lab.signal_dataset.dataset.load_snapshot", attempt_network_during_load)
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    with pytest.raises(RuntimeError, match="Network access is prohibited"):
        publish_dataset(snapshot, 4, tmp_path / "out-4h")


@pytest.fixture(scope="module")
def real_build():
    if os.environ.get("OKX_DATASET_CHECKPOINT") != "1":
        pytest.skip("Set OKX_DATASET_CHECKPOINT=1 after building both offline datasets")
    snapshot = Path("data/okx/snapshots/stage-0-first")
    first = Path("runs/stage-1/signal-dataset")
    replay = Path("runs/stage-1/signal-dataset-replay")
    table = pq.read_table(first / "dataset.parquet")
    assert table.equals(pq.read_table(replay / "dataset.parquet"))
    manifest_bytes = (first / "manifest.json").read_bytes()
    assert manifest_bytes == (replay / "manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    for build in (first, replay):
        assert hashlib.sha256((build / "dataset.parquet").read_bytes()).hexdigest() == manifest["dataset_file_sha256"]
    return load_snapshot(snapshot), table.to_pylist()


def test_real_feature_label_join_for_every_row(real_build):
    inputs, rows = real_build
    expected = {}
    for inst, hours in inputs.hours.items():
        targets = build_labels(hours, 1, hours[-1].decision_utc)
        for hour in hours:
            expected[inst, hour.decision_utc] = (hour.bar_open_utc, targets[hour.bar_open_utc])
    assert len(rows) == len(expected)
    for row in rows:
        bar_open, target = expected.pop((row["inst_id"], row["decision_utc"]))
        assert row["bar_open_utc"] == bar_open
        assert row["decision_utc"] == bar_open + HOUR
        assert (row["label_end_utc"], row["label_status"], row["label"]) == (
            target.label_end_utc, target.status, target.label
        )
        assert row["forward_return"] == (float(target.forward_return) if target.forward_return is not None else None)
    assert not expected

    by_bar = {(r["inst_id"], r["bar_open_utc"]): r for r in rows}
    halted = datetime(2022, 12, 18, 7, tzinfo=UTC)
    for inst in INSTRUMENTS:
        row = by_bar[inst, halted]
        assert row["decision_utc"].hour == 8 and row["label_end_utc"].hour == 9
        assert row["label_status"] == "masked" and row["label"] is None
        assert row["return_1h"] is not None

    inst = INSTRUMENTS[0]
    ordinary = datetime(2022, 12, 17, 7, tzinfo=UTC)
    current = by_bar[inst, ordinary]
    bars = {bar.bar_open_utc: bar for bar in inputs.hours[inst] if abs(bar.bar_open_utc - ordinary) <= HOUR}
    prior, entry, future = (bars[ordinary + delta * HOUR].ohlc[3] for delta in (-1, 0, 1))
    forward = (future - entry) / entry
    expected_label = "long" if forward > Decimal("0.0014") else "short" if forward < Decimal("-0.0014") else "no_trade"
    assert current["decision_utc"] == ordinary + HOUR
    assert current["label_end_utc"] == ordinary + 2 * HOUR
    assert current["return_1h"] == float(entry / prior - 1)
    assert (current["label_status"], current["label"], current["forward_return"]) == ("valid", expected_label, float(forward))
    print(f"{inst} {ordinary.isoformat()} closes {prior}, {entry}, {future}, label {expected_label}, return {forward}")


def test_real_features_match_truncated_inputs_exactly(real_build):
    inputs, rows = real_build
    by_decision = {(row["inst_id"], row["decision_utc"]): row for row in rows}
    decisions = sorted({row["decision_utc"] for row in rows})
    sampled = Random(20261206).sample(decisions, 200)
    incident = datetime(2022, 12, 18, tzinfo=UTC)
    cutoffs = sorted(set(sampled) | {incident + n * HOUR for n in (8, 18, 19, 20, 21)})
    for cutoff in cutoffs:
        truncated = replace(
            inputs,
            hours={inst: tuple(bar for bar in bars if bar.decision_utc <= cutoff)
                   for inst, bars in inputs.hours.items()},
            funding={inst: tuple(event for event in events if event.settlement_time <= cutoff)
                     for inst, events in inputs.funding.items()},
        )
        rebuilt = build_features(truncated, decision_utc=cutoff)
        for inst in INSTRUMENTS:
            expected = {name: by_decision[inst, cutoff][name] for name in FEATURE_ALLOWLIST}
            assert rebuilt[inst][cutoff] == expected, (inst, cutoff)
    print(f"{len(cutoffs)} cutoffs, {2 * len(cutoffs)} exact swap-row comparisons")


def test_real_dm6_multi_horizon_builds_and_1h_parity():
    if os.environ.get("OKX_DATASET_CHECKPOINT") != "1":
        pytest.skip("Set OKX_DATASET_CHECKPOINT=1 after building offline datasets")
    v1_dir = Path("runs/stage-1/signal-dataset")
    verify_1h = Path("runs/stage-1/signal-dataset-1h-verify")
    if not verify_1h.exists():
        pytest.skip("Set up DM6.1 multi-horizon builds before running parity check")
    assert (verify_1h / "dataset.parquet").read_bytes() == (v1_dir / "dataset.parquet").read_bytes()
    assert (verify_1h / "manifest.json").read_bytes() == (v1_dir / "manifest.json").read_bytes()

    base_table = pq.read_table(v1_dir / "dataset.parquet")
    key_and_features = ["inst_id", "bar_open_utc", "decision_utc", *FEATURE_ALLOWLIST]
    base_projection = base_table.select(key_and_features)
    inputs = load_snapshot(Path("data/okx/snapshots/stage-0-first"))

    for horizon in (4, 8):
        primary = Path(f"runs/stage-1/signal-dataset-{horizon}h")
        replay = Path(f"runs/stage-1/signal-dataset-{horizon}h-replay")
        parquet_bytes = (primary / "dataset.parquet").read_bytes()
        manifest_bytes = (primary / "manifest.json").read_bytes()
        assert parquet_bytes == (replay / "dataset.parquet").read_bytes()
        assert manifest_bytes == (replay / "manifest.json").read_bytes()
        manifest = json.loads(manifest_bytes)
        assert manifest["horizon_hours"] == horizon
        assert hashlib.sha256(parquet_bytes).hexdigest() == manifest["dataset_file_sha256"]
        table = pq.read_table(primary / "dataset.parquet")
        assert table.select(key_and_features).equals(base_projection)
        expected = {}
        for inst, hours in inputs.hours.items():
            targets = build_labels(hours, horizon, hours[-1].decision_utc)
            for hour in hours:
                expected[inst, hour.decision_utc] = targets[hour.bar_open_utc]
        for row in table.select(["inst_id", "decision_utc", "label_end_utc", "label_status", "label", "forward_return"]).to_pylist():
            target = expected.pop((row["inst_id"], row["decision_utc"]))
            assert (row["label_end_utc"], row["label_status"], row["label"]) == (
                target.label_end_utc, target.status, target.label
            )
            assert row["forward_return"] == (float(target.forward_return) if target.forward_return is not None else None)
        assert not expected


def test_real_dm7_v2_multi_horizon_builds_and_v1_column_identity():
    if os.environ.get("OKX_DATASET_CHECKPOINT") != "1":
        pytest.skip("Set OKX_DATASET_CHECKPOINT=1 after building offline datasets")
    v2_1h = Path("runs/stage-1/signal-dataset-v2-1h")
    if not v2_1h.exists():
        pytest.skip("Set up DM7.1 Schema Version 2 builds before running v2 parity check")

    v1_dirs = {
        1: Path("runs/stage-1/signal-dataset"),
        4: Path("runs/stage-1/signal-dataset-4h"),
        8: Path("runs/stage-1/signal-dataset-8h"),
    }
    v1_cols = [field.name for field in SCHEMA]
    v2_key_and_features = ["inst_id", "bar_open_utc", "decision_utc", *FEATURE_ALLOWLIST_V2]
    base_v2_projection = None

    for horizon in (1, 4, 8):
        primary = Path(f"runs/stage-1/signal-dataset-v2-{horizon}h")
        replay = Path(f"runs/stage-1/signal-dataset-v2-{horizon}h-replay")
        p_bytes = (primary / "dataset.parquet").read_bytes()
        m_bytes = (primary / "manifest.json").read_bytes()
        assert p_bytes == (replay / "dataset.parquet").read_bytes()
        assert m_bytes == (replay / "manifest.json").read_bytes()
        manifest = json.loads(m_bytes)
        assert manifest["schema_version"] == 2
        assert manifest["horizon_hours"] == horizon
        assert tuple(manifest["feature_allowlist"]) == FEATURE_ALLOWLIST_V2
        assert hashlib.sha256(p_bytes).hexdigest() == manifest["dataset_file_sha256"]

        t_v2 = pq.read_table(primary / "dataset.parquet")
        t_v1 = pq.read_table(v1_dirs[horizon] / "dataset.parquet")
        assert t_v2.schema == SCHEMA_V2
        assert t_v2.select(v1_cols).equals(t_v1)

        proj = t_v2.select(v2_key_and_features)
        if base_v2_projection is None:
            base_v2_projection = proj
        else:
            assert proj.equals(base_v2_projection)

    inputs = load_snapshot(Path("data/okx/snapshots/stage-0-first"))
    rows_1h = pq.read_table(v2_1h / "dataset.parquet").to_pylist()
    by_decision = {(row["inst_id"], row["decision_utc"]): row for row in rows_1h}
    decisions = sorted({row["decision_utc"] for row in rows_1h})
    sampled = Random(20261206).sample(decisions, 200)
    incident = datetime(2022, 12, 18, tzinfo=UTC)
    cutoffs = sorted(set(sampled) | {incident + n * HOUR for n in (8, 18, 19, 20, 21)})
    for cutoff in cutoffs:
        truncated = replace(
            inputs,
            hours={inst: tuple(bar for bar in bars if bar.decision_utc <= cutoff) for inst, bars in inputs.hours.items()},
            funding={inst: tuple(ev for ev in evs if ev.settlement_time <= cutoff) for inst, evs in inputs.funding.items()},
        )
        rebuilt = build_features(truncated, decision_utc=cutoff, schema_version=2)
        for inst in INSTRUMENTS:
            expected = {name: by_decision[inst, cutoff][name] for name in FEATURE_ALLOWLIST_V2}
            assert rebuilt[inst][cutoff] == expected, (inst, cutoff)
