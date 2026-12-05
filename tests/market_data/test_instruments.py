import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest


SWAPS = ("BTC-USDT-SWAP", "ETH-USDT-SWAP")
TERMS = {
    "ctVal": "0.0100",
    "ctMult": "",
    "ctValCcy": "BTC",
    "tickSz": "0.1",
    "lotSz": "0.01",
    "listTime": "1573200000000",
}


@pytest.fixture
def exchange(monkeypatch):
    requests = []
    bodies = {}
    for inst_id in SWAPS:
        row = {"instType": "SWAP", "instId": inst_id, "extra": "retain", **TERMS}
        row["ctValCcy"] = inst_id.split("-")[0]
        bodies[inst_id] = (json.dumps({"code": "0", "data": [row]}, indent=2) + "\n").encode()

    def respond(transport, request):
        requests.append(request)
        return httpx.Response(200, content=bodies[request.url.params["instId"]])

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", respond)
    return requests, bodies


def fetch(store: Path, snapshot: str = "review"):
    from okx_lab.market_data.__main__ import main

    main(["fetch", "--window", "longest-common", "--snapshot", snapshot, "--store", str(store)])


def test_fetch_captures_unsigned_production_responses(tmp_path, exchange):
    requests, bodies = exchange
    before = datetime.now(UTC)
    fetch(tmp_path)
    after = datetime.now(UTC)
    directory = tmp_path / "snapshots" / "review"
    manifest = json.loads((directory / "manifest.json").read_bytes())
    assert manifest["snapshot_id"] == "review"
    entries = manifest["instruments"]
    assert set(entries) == set(SWAPS)
    assert len(requests) == 2
    for request in requests:
        inst_id = request.url.params["instId"]
        assert request.method == "GET"
        assert str(request.url).split("?")[0] == "https://www.okx.com/api/v5/public/instruments"
        assert dict(request.url.params) == {"instType": "SWAP", "instId": inst_id}
        assert request.headers["x-simulated-trading"] == "0"
        assert "authorization" not in request.headers
        assert not any(key.startswith("ok-access-") for key in request.headers)

        entry = entries[inst_id]
        raw = (directory / entry["path"]).read_bytes()
        assert raw == bodies[inst_id]
        assert entry["sha256"] == hashlib.sha256(raw).hexdigest()
        assert entry["url"] == str(request.url)
        retrieved = datetime.fromisoformat(entry["retrieved_at"])
        assert retrieved.utcoffset() == timedelta(0)
        assert before <= retrieved <= after
        assert entry["terms"] == {**TERMS, "ctValCcy": inst_id.split("-")[0]}


@pytest.mark.parametrize("defect", ["missing_field", "wrong_swap", "api_error"])
def test_invalid_second_response_leaves_snapshot_retryable(tmp_path, exchange, defect):
    requests, bodies = exchange
    original = bodies[SWAPS[1]]
    payload = json.loads(original)
    if defect == "missing_field":
        del payload["data"][0]["ctMult"]
    elif defect == "wrong_swap":
        payload["data"][0]["instId"] = SWAPS[0]
    else:
        payload = {"code": "50011", "msg": "Rate limit reached", "data": []}
    bodies[SWAPS[1]] = json.dumps(payload).encode()

    with pytest.raises(SystemExit) as failure:
        fetch(tmp_path)
    assert failure.value.code != 0
    assert len(requests) == 2
    assert not (tmp_path / "snapshots" / "review").exists()

    bodies[SWAPS[1]] = original
    fetch(tmp_path)
    assert (tmp_path / "snapshots" / "review" / "manifest.json").is_file()


def test_published_snapshot_cannot_be_overwritten(tmp_path, exchange):
    fetch(tmp_path)
    manifest = tmp_path / "snapshots" / "review" / "manifest.json"
    original = manifest.read_bytes()
    with pytest.raises(SystemExit) as failure:
        fetch(tmp_path)
    assert failure.value.code != 0
    assert manifest.read_bytes() == original
    assert len(exchange[0]) == 2


def test_snapshot_id_stays_inside_store(tmp_path, exchange):
    with pytest.raises(SystemExit) as failure:
        fetch(tmp_path, "../escape")
    assert failure.value.code != 0
    assert not exchange[0]
