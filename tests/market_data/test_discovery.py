import httpx
import pytest

from okx_lab.market_data.discovery import get_page, probe_history, archive_listing


def test_transient_failures_back_off_then_succeed():
    attempts = iter([(429, {}), (200, {"code": "50011"}), (200, {"code": "0", "data": []})])
    delays = []
    def respond(request):
        assert request.headers["x-simulated-trading"] == "0"
        status, data = next(attempts)
        return httpx.Response(status, json=data)
    with httpx.Client(base_url="https://www.okx.com", transport=httpx.MockTransport(respond)) as client:
        page = get_page(client, "/public", {}, delays.append)
    assert page["data"] == []
    assert page["attempts"] == 3
    assert delays == [1, 2]


@pytest.mark.parametrize("status, attempts", [(503, 3), (403, 1)])
def test_errors_are_inconclusive(status, attempts):
    transport = httpx.MockTransport(lambda req: httpx.Response(status))
    with httpx.Client(base_url="https://www.okx.com", transport=transport) as client:
        page = get_page(client, "/public", {}, lambda _: None)
    assert "error" in page and "data" not in page
    assert page["attempts"] == attempts


def test_repeated_oi_page_is_not_a_boundary():
    calls = []
    def read(path, params):
        calls.append(params)
        return {"data": [["1000", "1", "2", "3"]]}
    result = probe_history(read, "oi", "BTC-USDT-SWAP", 5000)
    assert result["termination"] == "repeated_page"
    assert any(p.get("end") == "1000" for p in calls)


def test_monthly_catalog_keeps_exact_instrument():
    def read(path, params):
        assert params["dateAggrType"] == "monthly"
        assert params["instFamilyList"] == "BTC-USDT"
        files = [{"filename": f"{inst}-funding-rate.zip", "url": inst} for inst in
                 ("BTC-USDT-SWAP", "ETH-USDT-SWAP")]
        return {"data": [{"details": [{"groupDetails": files}]}]}
    page = archive_listing(read, "BTC-USDT-SWAP", "3", 1000, 2000)
    assert [f["url"] for f in page["files"]] == ["BTC-USDT-SWAP"]


def test_funding_uses_older_cursor_and_records_boundary_errors():
    from datetime import UTC, datetime

    end = int(datetime(2026, 12, 5, tzinfo=UTC).timestamp() * 1000)
    september = int(datetime(2026, 9, 5, tzinfo=UTC).timestamp() * 1000)
    day = 86_400_000
    cursors = []
    def read(path, params):
        assert path.endswith("/funding-rate-history")
        cursor = int(params["after"])
        cursors.append(cursor)
        if cursor == september - day:
            return {"error": "timeout"}
        if cursor == end:
            return {"data": [{"fundingTime": str(september)}]}
        return {"data": []}

    result = probe_history(read, "funding", "ETH-USDT-SWAP", end)
    assert result["oldest"] == september
    assert result["termination"] == "empty"
    assert result["boundary_probes"]["outside"]["error"] == "timeout"
    assert cursors == [september + day, september - day, end, september]


def test_candle_discovery_records_earliest_available_hour():
    from okx_lab.market_data.discovery import HOUR, candle_probes

    def read(path, params):
        hour = int(params["after"]) // HOUR - 1
        return {"data": [[str(hour * HOUR)]] if hour >= 17 else []}

    result = candle_probes(read, "BTC-USDT-SWAP", HOUR, 100 * HOUR)
    assert result["oldest"] == 17 * HOUR
    assert result["newest"] == 99 * HOUR


def test_transport_exhaustion_records_each_failed_attempt():
    def timeout(request):
        raise httpx.ReadTimeout("timed out", request=request)
    delays = []
    with httpx.Client(base_url="https://www.okx.com", transport=httpx.MockTransport(timeout)) as client:
        page = get_page(client, "/public", {}, delays.append)
    assert page["failures"] == ["timed out"] * 3
    assert delays == [1, 2]
    assert "error" in page and "data" not in page
