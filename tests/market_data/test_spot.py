import json
from pathlib import Path

import httpx

from okx_lab.market_data.spot import fetch_spot_rows, verify_snapshot

def test_fetch_spot_rows_paginates_unsigned_public_requests():
    calls = []
    def handler(request):
        calls.append(request)
        after = int(request.url.params["after"])
        if after > 1000:
            return httpx.Response(200, json={"code": "0", "data": [["1000", "1", "2", "0.5", "1.5", "0", "0", "1"]], "msg": ""})
        return httpx.Response(200, json={"code": "0", "data": []})
    client = httpx.Client(transport=httpx.MockTransport(handler), base_url="https://www.okx.com")
    rows = fetch_spot_rows(client, "BTC-USDT", as_of_ms=2000, start_ms=900)
    assert rows == []
    assert calls[0].url.params["flag"] == "0"
    assert calls[0].url.path == "/api/v5/market/history-candles"

def test_verify_snapshot_checks_manifest_checksum(tmp_path: Path):
    data = tmp_path / "spot.parquet"
    import pyarrow as pa, pyarrow.parquet as pq
    pq.write_table(pa.table({"inst_id": ["BTC-USDT"], "is_masked": [False]}), data)
    import hashlib
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"instruments": {"BTC-USDT": 1, "ETH-USDT": 0}, "series": {"candles": {"path": "spot.parquet", "file_sha256": hashlib.sha256(data.read_bytes()).hexdigest(), "row_count": 1}}}))
    assert verify_snapshot(manifest)["verdict"] == "PASS"
