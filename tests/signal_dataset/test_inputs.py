from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from okx_lab.signal_dataset.inputs import extract_quote_volumes, load_snapshot


def test_quote_volume_matches_confirmed_ohlc_and_ignores_contract_units():
    stamp = datetime(2022, 3, 1, tzinfo=UTC)
    candles = {stamp: (Decimal(1),) * 4}
    raw = [str(int(stamp.timestamp() * 1000)), "1", "1", "1", "1", "999", "999", "0", "1"]
    volumes = extract_quote_volumes(candles, [{"index": 0, "sha256": "source", "data": [
        raw, [*raw[:5], "123", "456", "0", "1"], [*raw[:7], "6", "0"],
    ]}])
    assert volumes[stamp][0] == 0
    assert volumes[stamp][1] == ("page-0#source",)
    with pytest.raises(ValueError, match="Conflicting"):
        extract_quote_volumes(candles, [{"index": 0, "sha256": "source", "data": [
            raw, [*raw[:7], "42", "1"],
        ]}])


@pytest.mark.parametrize("value", ["", "-1", "NaN", "Infinity"])
def test_invalid_quote_volume_is_unavailable(value):
    stamp = datetime(2022, 3, 1, tzinfo=UTC)
    raw = [str(int(stamp.timestamp() * 1000)), "1", "1", "1", "1", "9", "9", value, "1"]
    assert extract_quote_volumes({stamp: (Decimal(1),) * 4}, [
        {"index": 0, "sha256": "x", "data": [raw]},
    ]) == {}


def test_snapshot_identity_is_required(tmp_path: Path):
    with pytest.raises(ValueError, match="stage-0-first"):
        load_snapshot(tmp_path)
