from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest

from okx_lab.market_data.open_interest import (
    evaluate_oi_eligibility,
    fetch_rest_open_interest,
    parse_rest_oi_rows,
    probe_oi_archive_catalog,
)


def utc_ms(iso: str) -> int:
    return int(datetime.fromisoformat(iso).astimezone(UTC).timestamp() * 1000)


def make_oi_row(ts_ms: int, oi_contracts: str, ct_val: str = "0.01", price: str = "42000") -> list[str]:
    oi_ccy = str(Decimal(oi_contracts) * Decimal(ct_val))
    oi_usd = str(Decimal(oi_ccy) * Decimal(price))
    return [str(ts_ms), oi_contracts, oi_ccy, oi_usd]


def test_parse_rest_oi_normalizes_contracts_and_availability_time():
    t0 = utc_ms("2026-12-05T15:00:00+00:00")
    t1 = utc_ms("2026-12-05T16:00:00+00:00")
    t_off = t1 + 60_000
    t_neg = utc_ms("2026-12-05T14:00:00+00:00")
    t_unit = utc_ms("2026-12-05T13:00:00+00:00")

    raw = [
        make_oi_row(t1, "3204850.97", ct_val="0.01"),
        make_oi_row(t0, "0", ct_val="0.01"),
        make_oi_row(t_off, "100", ct_val="0.01"),
        [str(t_neg), "-5", "-0.05", "-2100"],
        [str(t_unit), "1000", "1000", "42000000"],  # 1.0 != 0.01 contract size
    ]
    parsed = parse_rest_oi_rows(
        raw,
        "BTC-USDT-SWAP",
        source="rest:oi:p0",
        contract_size=Decimal("0.01"),
    )
    assert [r["observation_time_ms"] for r in parsed["rows"]] == [t1, t0]
    assert parsed["rows"][0]["oi_contracts"] == Decimal("3204850.97")
    assert parsed["rows"][0]["source_interval"] == "1H"
    assert parsed["rows"][0]["available_from_ms"] == t1

    reasons = {(d["observation_time_ms"], d["reason"]) for d in parsed["defects"]}
    assert reasons == {
        (t_off, "off_grid_timestamp"),
        (t_neg, "negative_open_interest"),
        (t_unit, "contract_unit_mismatch"),
    }


def test_short_oi_on_either_swap_disables_feature_without_shortening_common_window():
    w_start = utc_ms("2022-03-01T00:00:00+00:00")
    w_end = utc_ms("2026-12-05T17:00:00+00:00")
    short_start = utc_ms("2026-10-06T18:00:00+00:00")

    # BTC has only the last ~60 days of hourly OI; ETH has full window in this synthetic check.
    btc_rows = [
        {
            "inst_id": "BTC-USDT-SWAP",
            "observation_time_ms": ts,
            "available_from_ms": ts,
            "source_interval": "1H",
            "oi_contracts": Decimal("1000"),
            "source": "rest:btc",
        }
        for ts in range(short_start, w_end, 3_600_000)
    ]
    eth_rows = [
        {
            "inst_id": "ETH-USDT-SWAP",
            "observation_time_ms": ts,
            "available_from_ms": ts,
            "source_interval": "1H",
            "oi_contracts": Decimal("5000"),
            "source": "rest:eth",
        }
        for ts in range(w_start, w_end, 3_600_000)
    ]

    decision = evaluate_oi_eligibility(
        rows_by_instrument={"BTC-USDT-SWAP": btc_rows, "ETH-USDT-SWAP": eth_rows},
        window_start_ms=w_start,
        window_end_ms=w_end,
        archive_status={"BTC-USDT-SWAP": {"supported": False, "reason": "no_oi_archive_module"},
                        "ETH-USDT-SWAP": {"supported": False, "reason": "no_oi_archive_module"}},
    )
    assert decision["oi_feature_eligible"] is False
    # Common required-series window MUST remain untouched!
    assert decision["common_window_start_ms"] == w_start
    assert decision["common_window_end_ms"] == w_end
    assert decision["instruments"]["BTC-USDT-SWAP"]["eligible"] is False
    assert decision["instruments"]["BTC-USDT-SWAP"]["uncovered_start_ms"] == w_start
    assert decision["instruments"]["BTC-USDT-SWAP"]["uncovered_end_ms"] == short_start
    assert decision["instruments"]["ETH-USDT-SWAP"]["eligible"] is True


def test_full_oi_coverage_on_both_swaps_enables_feature():
    w_start = utc_ms("2026-11-01T00:00:00+00:00")
    w_end = utc_ms("2026-11-02T00:00:00+00:00")
    rows_by_inst = {
        inst: [
            {
                "inst_id": inst,
                "observation_time_ms": ts,
                "available_from_ms": ts,
                "source_interval": "1H",
                "oi_contracts": Decimal("2500"),
                "source": f"rest:{inst}",
            }
            for ts in range(w_start, w_end, 3_600_000)
        ]
        for inst in ("BTC-USDT-SWAP", "ETH-USDT-SWAP")
    }
    decision = evaluate_oi_eligibility(
        rows_by_instrument=rows_by_inst,
        window_start_ms=w_start,
        window_end_ms=w_end,
    )
    assert decision["oi_feature_eligible"] is True
    assert decision["reason"] == "validated_full_window_coverage"


def test_fetch_rest_oi_and_archive_catalog_probe_assert_unsigned_production():
    t1 = utc_ms("2026-12-05T16:00:00+00:00")
    t0 = utc_ms("2026-12-05T15:00:00+00:00")

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("x-simulated-trading") == "0"
        assert "ok-access-key" not in {k.lower() for k in request.headers}
        if request.url.path.endswith("/open-interest-history"):
            cursor = int(request.url.params["end"])
            if cursor > t1:
                data = [make_oi_row(t1, "100"), make_oi_row(t0, "95")]
            else:
                data = []
            return httpx.Response(200, json={"code": "0", "data": data})
        # Catalog probe for unsupported OI module returns OKX parameter error code
        return httpx.Response(200, json={"code": "51000", "msg": "Parameter module error", "data": []})

    with httpx.Client(base_url="https://www.okx.com", transport=httpx.MockTransport(respond)) as client:
        bundle = fetch_rest_open_interest(
            client,
            "BTC-USDT-SWAP",
            as_of_ms=t1 + 1_000,
            contract_size=Decimal("0.01"),
            sleep=lambda _: None,
        )
        cat = probe_oi_archive_catalog(
            client,
            "BTC-USDT-SWAP",
            begin_ms=utc_ms("2026-10-01T00:00:00+00:00"),
            end_ms=utc_ms("2026-11-01T00:00:00+00:00"),
            sleep=lambda _: None,
        )

    assert bundle["termination"] == "empty"
    assert len(bundle["rows"]) == 2
    assert cat["supported"] is False
