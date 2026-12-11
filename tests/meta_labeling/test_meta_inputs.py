import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from okx_lab.direction_model.splits import HOLDOUT_START
from okx_lab.market_data.instruments import INSTRUMENTS
from okx_lab.market_data.snapshot import canonical_json_sha256
from okx_lab.meta_labeling import inputs as meta_inputs
from okx_lab.meta_labeling.inputs import FEATURE_ORDER, features_at, load_development_inputs
from okx_lab.meta_labeling.primary import primary_side
from okx_lab.signal_dataset.inputs import HOUR, Funding, Hour, Inputs

EXPECTED_FEATURE_ORDER = (
    "return_1h", "return_4h", "return_24h", "range_fraction_1h", "realized_volatility_24h",
    "volume_ratio_24h", "range_ratio_24h", "last_realized_funding_rate", "other_swap_return_1h",
    "other_swap_return_24h", "hour_of_day_utc", "day_of_week_utc", "funding_rate_mean_3",
    "funding_rate_mean_21", "funding_rate_change_1", "funding_rate_zscore_21", "return_72h",
    "return_168h", "close_position_168h", "realized_volatility_168h", "volatility_ratio_24h_168h",
    "other_swap_return_4h", "return_spread_24h",
)


@pytest.fixture
def snapshot(tmp_path, monkeypatch):
    start = HOLDOUT_START - 2 * HOUR
    end = HOLDOUT_START + HOUR
    monkeypatch.setattr(meta_inputs, "TRAIN_START", start)

    def persist(name, value):
        path = tmp_path / name
        if isinstance(value, pa.Table):
            pq.write_table(value, path)
        else:
            path.write_text(json.dumps(value), encoding="ascii")
        return {"path": name, "file_sha256": hashlib.sha256(path.read_bytes()).hexdigest()}

    def ms(stamp):
        return int(stamp.timestamp() * 1000)

    outages = []
    outage_digest = canonical_json_sha256(outages)
    outage_meta = persist("outages.json", outages)
    mask = {
        "window_start_ms": ms(start),
        "window_end_ms": ms(end),
        "masked_hours_utc": {inst: [] for inst in INSTRUMENTS},
        "outage_list_canonical_sha256": outage_digest,
        "outages_file_sha256": outage_meta["file_sha256"],
    }
    candles, settlements, raw = [], [], {}
    for inst in INSTRUMENTS:
        raw_rows = []
        for index in range(3):
            opening = start + index * HOUR
            price = Decimal(100 + index)
            candles.append({
                "inst_id": inst, "open_time": opening, "close_time": opening + HOUR,
                "open": price, "high": price, "low": price, "close": price, "is_masked": False,
            })
            settlements.append({
                "inst_id": inst, "settlement_time": opening + HOUR,
                "realized_rate": Decimal("0.0001"),
            })
            raw_rows.append([str(ms(opening)), *([str(price)] * 4), "10", "10", "1000", "1"])
        raw[inst] = {"rest_1h": persist(f"{inst}.json", [{"index": 1, "sha256": "page", "data": raw_rows}])}

    manifest = {
        "snapshot_id": "stage-0-first",
        "window_start_ms": ms(start),
        "frozen_window_end_ms": ms(end),
        "series": {
            "candles": persist("candles.parquet", pa.Table.from_pylist(candles)),
            "funding": persist("funding.parquet", pa.Table.from_pylist(settlements)),
        },
        "evidence": {"hourly_mask": persist("mask.json", mask), "outages": outage_meta},
        "digests": {"outage_list_canonical_sha256": outage_digest},
        "raw": raw,
    }
    manifest_meta = persist("manifest.json", manifest)
    monkeypatch.setattr(meta_inputs, "APPROVED_STAGE0_MANIFEST_SHA256", manifest_meta["file_sha256"])
    return tmp_path


def test_snapshot_manifest_uses_frozen_production_pin():
    assert meta_inputs.APPROVED_STAGE0_MANIFEST_SHA256 == (
        "e37e6bab28d27b56200998c5723dc885a917413dc7a759889bc85b2b0e438909"
    )


def test_snapshot_filters_bars_and_funding_before_materializing_rows(snapshot, monkeypatch):
    read_table = pq.read_table
    slices = {}

    def observe(*args, **kwargs):
        table = read_table(*args, **kwargs)
        for field in ("open_time", "settlement_time"):
            if field in table.column_names:
                slices[field] = table[field].to_pylist()
        return table

    monkeypatch.setattr(pq, "read_table", observe)
    data = load_development_inputs(snapshot)
    for inst in INSTRUMENTS:
        assert [hour.decision_utc for hour in data.hours[inst]] == [HOLDOUT_START - HOUR, HOLDOUT_START]
        assert [event.settlement_time for event in data.funding[inst]] == [HOLDOUT_START - HOUR, HOLDOUT_START]
        assert data.hours[inst][0].volume_usdt == Decimal("1000")
    assert max(slices["open_time"]) == HOLDOUT_START - HOUR
    assert max(slices["settlement_time"]) == HOLDOUT_START
    assert "manifest.json" in data.input_file_sha256
    with pytest.raises(ValueError, match="wall"):
        load_development_inputs(snapshot, through_utc=HOLDOUT_START + HOUR)


@pytest.mark.parametrize(("file", "message"), [
    ("manifest.json", "manifest SHA-256"),
    ("candles.parquet", "file SHA-256"),
    ("funding.parquet", "file SHA-256"),
    ("mask.json", "file SHA-256"),
    ("BTC-USDT-SWAP.json", "file SHA-256"),
])
def test_snapshot_rejects_modified_inputs(snapshot, file, message):
    path = snapshot / file
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match=message):
        load_development_inputs(snapshot)


@pytest.mark.parametrize(("rule", "feature"), [
    ("momentum_24h", "return_24h"),
    ("momentum_168h", "return_168h"),
])
@pytest.mark.parametrize(("value", "side"), [(0.2, 1), (-0.1, -1), (0.0, None), (None, None)])
def test_primary_side_sign_zero_and_null(rule, feature, value, side):
    assert primary_side(rule, {feature: value}) == side


def test_v2_feature_order_and_primary_sides_ignore_future_bars_and_funding():
    start = datetime(2024, 3, 1, tzinfo=UTC)
    decision = start + 169 * HOUR
    hours = {}
    for inst in INSTRUMENTS:
        hours[inst] = tuple(
            Hour(inst, start + index * HOUR, ohlc=(Decimal(100 + index),) * 4, volume_usdt=Decimal(index + 1))
            for index in range(170)
        )
    future_funding = Funding(decision + HOUR, Decimal("0.005"))
    original = Inputs(hours, {inst: (future_funding,) for inst in INSTRUMENTS}, {}, "", {})
    perturbed = replace(
        original,
        hours={
            inst: (*series[:-1], replace(series[-1], ohlc=(Decimal(1),) * 4, volume_usdt=Decimal(0)))
            for inst, series in hours.items()
        },
        funding={inst: (replace(future_funding, realized_rate=Decimal("-0.04")),) for inst in INSTRUMENTS},
    )
    original_rows = features_at(original, decision_utc=decision)
    perturbed_rows = features_at(perturbed, decision_utc=decision)
    assert FEATURE_ORDER == EXPECTED_FEATURE_ORDER
    assert original_rows == perturbed_rows
    for inst in INSTRUMENTS:
        assert tuple(original_rows[inst]) == EXPECTED_FEATURE_ORDER
        for rule in ("momentum_24h", "momentum_168h"):
            assert primary_side(rule, original_rows[inst]) == primary_side(rule, perturbed_rows[inst]) == 1
