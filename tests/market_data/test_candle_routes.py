"""Opt-in comparison of unsigned OKX production and demo candle responses."""

import json
import os
from datetime import datetime, timezone
from decimal import Decimal
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pytest


def fetch_closed_candles(url: str, flag: str) -> dict[int, tuple[Decimal, ...]]:
    headers = {
        "Accept": "application/json",
        "User-Agent": "okx-jev-trading-lab/candle-comparison",
        "x-simulated-trading": flag,
    }
    request = Request(url, headers=headers)
    try:
        with urlopen(request, timeout=20) as response:
            payload = json.load(response)
    except HTTPError as exc:
        detail = exc.read(400).decode("utf-8", errors="replace")
        pytest.fail(f"flag={flag}: OKX returned HTTP {exc.code}: {detail}")
    assert payload["code"] == "0", f"flag={flag}: {payload.get('msg')}"
    return {
        int(row[0]): tuple(Decimal(value) for value in row[1:6])
        for row in payload["data"]
        if row[8] == "1"
    }


@pytest.mark.skipif(
    os.environ.get("OKX_COMPARE_PUBLIC_ROUTES") != "1",
    reason="Set OKX_COMPARE_PUBLIC_ROUTES=1 to query OKX",
)
def test_compare_public_candle_routes() -> None:
    hour_ms = 3_600_000
    last_hour = int(datetime.now(timezone.utc).timestamp()) // 3600
    end_ms = (last_hour - 24) * hour_ms
    query = urlencode(
        {"instId": "BTC-USDT-SWAP", "bar": "1H", "after": end_ms, "limit": 3}
    )
    url = f"https://www.okx.com/api/v5/market/history-candles?{query}"
    production = fetch_closed_candles(url, "0")
    demo = fetch_closed_candles(url, "1")
    expected = {end_ms - n * hour_ms for n in (1, 2, 3)}
    assert production.keys() == expected, f"flag=0 returned {sorted(production)}"
    assert demo.keys() == expected, f"flag=1 returned {sorted(demo)}"
    for timestamp in sorted(expected):
        match = production[timestamp] == demo[timestamp]
        hour = datetime.fromtimestamp(timestamp / 1000, timezone.utc).isoformat()
        prod_values = ", ".join(map(str, production[timestamp]))
        demo_values = ", ".join(map(str, demo[timestamp]))
        print(f"{hour} OHLCV match={match} flag=0 [{prod_values}] flag=1 [{demo_values}]")
