import io
import zipfile
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest

from okx_lab.market_data.candles import (
    acquire_or_load_candle_store,
    build_candle_review_report,
    derive_archive_hours,
    fetch_rest_candles,
    measure_zero_volume_halt,
    parse_archive_minute_zip,
    parse_rest_candle_rows,
    reconcile_candles,
)


def utc_ms(iso: str) -> int:
    return int(datetime.fromisoformat(iso).astimezone(UTC).timestamp() * 1000)


def make_rest_1h_row(
    ts_ms: int,
    o: str,
    h: str,
    l: str,
    c: str,
    vol: str,
    ct_val: str = "0.01",
    confirm: str = "1",
) -> list[str]:
    vol_ccy = str(Decimal(vol) * Decimal(ct_val))
    vol_quote = str(Decimal(vol_ccy) * Decimal(c))
    return [str(ts_ms), o, h, l, c, vol, vol_ccy, vol_quote, confirm]


def make_minute_zip(
    rows: list[tuple[str, str, str, str, str, str, str, int | str, str]],
    bom: bool = False,
) -> bytes:
    buf = io.BytesIO()
    lines = ["instrument_name,open,high,low,close,vol,vol_ccy,vol_quote,open_time,confirm"]
    for inst, o, h, l, c, vol, vol_ccy, ts, confirm in rows:
        lines.append(f"{inst},{o},{h},{l},{c},{vol},{vol_ccy},None,{ts},{confirm}")
    payload = ("\n".join(lines) + "\n").encode("utf-8-sig" if bom else "utf-8")
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("candlesticks.csv", payload)
    return buf.getvalue()


def test_rest_parser_skips_unconfirmed_bars_and_validates_ohlcv_and_contract_units():
    t0 = utc_ms("2026-12-05T14:00:00+00:00")
    t1 = utc_ms("2026-12-05T15:00:00+00:00")
    t2 = utc_ms("2026-12-05T16:00:00+00:00")
    t_bad_ohlc = utc_ms("2026-12-05T13:00:00+00:00")
    t_bad_unit = utc_ms("2026-12-05T12:00:00+00:00")

    raw = [
        make_rest_1h_row(t2, "42000", "42500", "41900", "42100", "100", confirm="0"),
        make_rest_1h_row(t1, "42100", "42300", "42000", "42200", "250.5", ct_val="0.01", confirm="1"),
        make_rest_1h_row(t0, "42000", "42000", "42000", "42000", "0", ct_val="0.01", confirm="1"),
        # High < Open -> invalid OHLC ordering
        [str(t_bad_ohlc), "42100", "42000", "41900", "41950", "10", "0.1", "4195", "1"],
        # volCcy != vol * 0.01 -> contract unit mismatch
        [str(t_bad_unit), "42000", "42100", "41900", "42050", "100", "10.0", "420500", "1"],
    ]
    parsed = parse_rest_candle_rows(
        raw,
        "BTC-USDT-SWAP",
        source="rest:btc:p0",
        contract_size=Decimal("0.01"),
    )
    assert parsed["unconfirmed_hours"] == [t2]
    assert [r["open_time_ms"] for r in parsed["rows"]] == [t1, t0]
    assert parsed["rows"][0]["close_time_ms"] == t1 + 3_600_000
    assert parsed["rows"][0]["volume_contracts"] == Decimal("250.5")
    assert parsed["rows"][1]["volume_contracts"] == Decimal("0")

    reasons = {(d["open_time_ms"], d["reason"]) for d in parsed["defects"]}
    assert reasons == {
        (t_bad_ohlc, "invalid_ohlc_order"),
        (t_bad_unit, "contract_unit_mismatch"),
    }


def test_leap_day_2024_hourly_grid_and_incomplete_window_edge():
    start = utc_ms("2024-02-28T23:00:00+00:00")
    end = utc_ms("2024-03-01T01:00:00+00:00")  # 26 hours across 2024-02-29 leap day
    raw = [
        make_rest_1h_row(ts, "60000", "60100", "59900", "60050", "120")
        for ts in range(start, end, 3_600_000)
    ]
    # Replace final hour with confirm="0" -> must leave that closed-window slot missing!
    raw[-1][-1] = "0"

    parsed = parse_rest_candle_rows(raw, "BTC-USDT-SWAP", "rest:leap", contract_size=Decimal("0.01"))
    missing_last = reconcile_candles(
        inst_id="BTC-USDT-SWAP",
        rest_rows=parsed["rows"],
        window_start_ms=start,
        window_end_ms=end,
    )
    assert missing_last["expected_count"] == 26
    assert missing_last["observed_in_window_count"] == 25
    assert missing_last["missing_hours"] == [end - 3_600_000]
    assert missing_last["valid"] is False

    # Confirm final hour -> full 26 leap-day boundary hours pass.
    raw[-1][-1] = "1"
    parsed_full = parse_rest_candle_rows(raw, "BTC-USDT-SWAP", "rest:leap-ok", contract_size=Decimal("0.01"))
    passing = reconcile_candles(
        inst_id="BTC-USDT-SWAP",
        rest_rows=parsed_full["rows"],
        window_start_ms=start,
        window_end_ms=end,
    )
    assert passing["valid"] is True
    assert passing["observed_in_window_count"] == 26
    assert passing["missing_hours"] == []


def test_complete_overlap_collapses_float_artifacts_and_missing_archive_minutes_do_not_fail_gate():
    h0 = utc_ms("2023-07-01T00:00:00+00:00")
    h1 = utc_ms("2023-07-01T01:00:00+00:00")
    h2 = utc_ms("2023-07-01T02:00:00+00:00")

    # Primary REST covers all 3 hours [h0, h3).
    rest_raw = [
        make_rest_1h_row(h0, "30066.4", "30100", "30022.1", "30050.2", "600"),
        make_rest_1h_row(h1, "30050.2", "30080", "30010", "30070", "300"),
        make_rest_1h_row(h2, "30070", "30090", "30060", "30085", "450"),
    ]
    rest_rows = parse_rest_candle_rows(
        rest_raw, "BTC-USDT-SWAP", "rest:2023-07", contract_size=Decimal("0.01")
    )["rows"]

    # Archive minutes:
    # - h0 has all 60 minutes with 2023-07 binary64 float expansion strings -> must collapse and verify!
    # - h1 has 58 minutes (missing :10 and :11) -> recorded diagnostically, must NOT fail gate!
    # - h2 has 0 archive minutes -> primary REST still stands!
    minute_rows = []
    for m in range(60):
        ts = h0 + m * 60_000
        o = "30066.400000000001455192" if m == 0 else "30055"
        hi = "30100" if m == 17 else "30070"
        lo = "30022.099999999998544808" if m == 3 else "30040"
        cl = "30050.200000000000727596" if m == 59 else "30055"
        minute_rows.append(("BTC-USDT-SWAP", o, hi, lo, cl, "10", "None", ts, "1"))

    for m in range(60):
        if m in (10, 11):
            continue
        ts = h1 + m * 60_000
        minute_rows.append(("BTC-USDT-SWAP", "30050.2", "30080", "30010", "30070", "5", "None", ts, "1"))

    zbytes = make_minute_zip(minute_rows, bom=True)
    arch_parsed = parse_archive_minute_zip(
        zbytes, "BTC-USDT-SWAP", "archive:2023-07.zip", contract_size=Decimal("0.01")
    )
    arch_hours = derive_archive_hours(arch_parsed["rows"], "BTC-USDT-SWAP")

    result = reconcile_candles(
        inst_id="BTC-USDT-SWAP",
        rest_rows=rest_rows,
        archive_hours=arch_hours,
        window_start_ms=h0,
        window_end_ms=h2 + 3_600_000,
    )
    assert result["valid"] is True
    assert len(result["rows"]) == 3
    by_h = {r["open_time_ms"]: r for r in result["rows"]}
    assert by_h[h0]["overlap_verified"] is True
    assert by_h[h0]["sources"] == ["archive:2023-07.zip", "rest:2023-07"]
    assert by_h[h1]["overlap_verified"] is False
    assert by_h[h2]["overlap_verified"] is False

    assert result["overlap"]["complete_hours_compared"] == 1
    assert result["overlap"]["agreed_count"] == 1
    assert result["overlap"]["conflict_count"] == 0
    assert result["overlap"]["partial_archive_hour_count"] == 1
    partial = result["overlap"]["partial_archive_hours"][0]
    assert partial["open_time_ms"] == h1
    assert partial["present_minutes"] == 58
    assert partial["missing_minute_intervals_ms"] == [[h1 + 10 * 60_000, h1 + 12 * 60_000]]


def test_complete_overlap_disagreement_surfaces_conflict_with_provenance():
    h0 = utc_ms("2025-08-01T00:00:00+00:00")
    rest_rows = parse_rest_candle_rows(
        [make_rest_1h_row(h0, "3000", "3050", "2980", "3020", "600", ct_val="0.1")],
        "ETH-USDT-SWAP",
        "rest:eth:p0",
        contract_size=Decimal("0.1"),
    )["rows"]

    # Complete 60-minute archive hour disagrees on high (3060 vs 3050) and volume (610 vs 600).
    minute_rows = []
    for m in range(60):
        ts = h0 + m * 60_000
        o = "3000" if m == 0 else "3010"
        hi = "3060" if m == 25 else "3020"
        lo = "2980" if m == 5 else "3000"
        cl = "3020" if m == 59 else "3010"
        vol = "20" if m == 0 else "10"
        minute_rows.append(("ETH-USDT-SWAP", o, hi, lo, cl, vol, str(Decimal(vol) * Decimal("0.1")), ts, "1"))

    arch_parsed = parse_archive_minute_zip(
        make_minute_zip(minute_rows),
        "ETH-USDT-SWAP",
        "archive:eth-2025-08.zip",
        contract_size=Decimal("0.1"),
    )
    arch_hours = derive_archive_hours(arch_parsed["rows"], "ETH-USDT-SWAP")
    result = reconcile_candles(
        inst_id="ETH-USDT-SWAP",
        rest_rows=rest_rows,
        archive_hours=arch_hours,
        window_start_ms=h0,
        window_end_ms=h0 + 3_600_000,
    )
    assert result["valid"] is False
    assert result["rows"] == []
    assert result["overlap"]["conflict_count"] == 1
    conflict = result["conflicts"][0]
    assert conflict["inst_id"] == "ETH-USDT-SWAP"
    assert conflict["open_time_ms"] == h0
    assert set(conflict["mismatched_fields"]) == {"high", "volume_contracts"}
    assert conflict["rest_sources"] == ["rest:eth:p0"]
    assert conflict["archive_sources"] == ["archive:eth-2025-08.zip"]


def test_archive_cross_check_volume_warning_threshold_and_ohlc_strictness():
    h_warn = utc_ms("2026-08-01T10:00:00+00:00")
    h_vol_err = utc_ms("2026-08-01T11:00:00+00:00")
    h_ohlc_err = utc_ms("2026-08-01T12:00:00+00:00")

    rest_rows = parse_rest_candle_rows(
        [
            # <= 0.01% volume diff (99995 vs 100000 = 0.005%) with exact OHLC -> warning, valid!
            make_rest_1h_row(h_warn, "60000", "60100", "59900", "60050", "99995"),
            # > 0.01% volume diff (99980 vs 100000 = 0.020%) with exact OHLC -> error!
            make_rest_1h_row(h_vol_err, "60000", "60100", "59900", "60050", "99980"),
            # 0% volume diff but 0.1 USDT close mismatch -> error!
            make_rest_1h_row(h_ohlc_err, "60000", "60100", "59900", "60050", "600"),
        ],
        "BTC-USDT-SWAP",
        "rest:btc:p0",
        contract_size=Decimal("0.01"),
    )["rows"]

    minute_rows = []
    # h_warn: archive sum = 100000 (diff = 5 / 100000 = 0.005% <= 0.01%)
    for m in range(60):
        vol = "99941" if m == 0 else "1"
        o = "60000" if m == 0 else "60020"
        hi = "60100" if m in (10, 59) else "60040"
        lo = "59900" if m == 20 else "59990"
        cl = "60050" if m == 59 else "60020"
        minute_rows.append(("BTC-USDT-SWAP", o, hi, lo, cl, vol, "None", h_warn + m * 60_000, "1"))

    # h_vol_err: archive sum = 100000 (diff = 20 / 100000 = 0.02% > 0.01%)
    for m in range(60):
        vol = "99941" if m == 0 else "1"
        o = "60000" if m == 0 else "60020"
        hi = "60100" if m in (10, 59) else "60040"
        lo = "59900" if m == 20 else "59990"
        cl = "60050" if m == 59 else "60020"
        minute_rows.append(("BTC-USDT-SWAP", o, hi, lo, cl, vol, "None", h_vol_err + m * 60_000, "1"))

    # h_ohlc_err: archive sum = 600 (exact), but final close = 60050.1 != 60050
    for m in range(60):
        o = "60000" if m == 0 else "60020"
        hi = "60100" if m in (10, 59) else "60040"
        lo = "59900" if m == 20 else "59990"
        cl = "60050.1" if m == 59 else "60020"
        minute_rows.append(("BTC-USDT-SWAP", o, hi, lo, cl, "10", "None", h_ohlc_err + m * 60_000, "1"))

    arch_hours = derive_archive_hours(
        parse_archive_minute_zip(make_minute_zip(minute_rows), "BTC-USDT-SWAP", "archive:2026-08.zip")["rows"],
        "BTC-USDT-SWAP",
    )

    # First check h_warn alone -> passes with 1 warning and 0 conflicts!
    warn_only = reconcile_candles(
        inst_id="BTC-USDT-SWAP",
        rest_rows=[r for r in rest_rows if r["open_time_ms"] == h_warn],
        archive_hours={"complete_hours": {h_warn: arch_hours["complete_hours"][h_warn]}, "partial_hours": [], "minute_conflicts": []},
        window_start_ms=h_warn,
        window_end_ms=h_warn + 3_600_000,
    )
    assert warn_only["valid"] is True
    assert len(warn_only["rows"]) == 1
    assert warn_only["rows"][0]["volume_contracts"] == Decimal("99995")
    assert warn_only["overlap"]["warning_count"] == 1
    assert warn_only["overlap"]["conflict_count"] == 0
    assert warn_only["warnings"][0]["open_time_ms"] == h_warn

    # Full 3-hour check -> h_vol_err and h_ohlc_err both become conflicts!
    all_three = reconcile_candles(
        inst_id="BTC-USDT-SWAP",
        rest_rows=rest_rows,
        archive_hours=arch_hours,
        window_start_ms=h_warn,
        window_end_ms=h_ohlc_err + 3_600_000,
    )
    assert all_three["valid"] is False
    assert [r["open_time_ms"] for r in all_three["rows"]] == [h_warn]
    assert [c["open_time_ms"] for c in all_three["conflicts"]] == [h_vol_err, h_ohlc_err]


def test_archive_only_hour_does_not_backfill_missing_primary_rest():
    h0 = utc_ms("2024-10-01T00:00:00+00:00")
    minute_rows = [
        ("BTC-USDT-SWAP", "60000", "60010", "59990", "60005", "1", "0.01", h0 + m * 60_000, "1")
        for m in range(60)
    ]
    arch_hours = derive_archive_hours(
        parse_archive_minute_zip(
            make_minute_zip(minute_rows), "BTC-USDT-SWAP", "archive:2024-10.zip", contract_size=Decimal("0.01")
        )["rows"],
        "BTC-USDT-SWAP",
    )
    result = reconcile_candles(
        inst_id="BTC-USDT-SWAP",
        rest_rows=[],
        archive_hours=arch_hours,
        window_start_ms=h0,
        window_end_ms=h0 + 3_600_000,
    )
    assert result["valid"] is False
    assert result["missing_hours"] == [h0]
    assert result["overlap"]["unbacked_archive_hour_count"] == 1


def test_measure_zero_volume_halt_identifies_exact_minute_and_hour_spans():
    base = utc_ms("2022-12-18T08:35:00+00:00")
    # Active 08:35..08:39, zero volume 08:40..18:49 (610 mins), active 18:50..18:54
    minutes = []
    total_mins = (utc_ms("2022-12-18T18:55:00+00:00") - base) // 60_000
    halt_start = utc_ms("2022-12-18T08:40:00+00:00")
    halt_end = utc_ms("2022-12-18T18:50:00+00:00")
    for i in range(total_mins):
        ts = base + i * 60_000
        vol = Decimal("0") if halt_start <= ts < halt_end else Decimal("12")
        minutes.append({"open_time_ms": ts, "volume_contracts": vol})

    measured = measure_zero_volume_halt(minutes)
    assert measured["start_ms"] == halt_start
    assert measured["end_ms"] == halt_end
    assert measured["duration_minutes"] == 610
    assert measured["affected_hour_count"] == 11
    assert measured["affected_hours_start_ms"] == utc_ms("2022-12-18T08:00:00+00:00")
    assert measured["affected_hours_end_ms"] == utc_ms("2022-12-18T19:00:00+00:00")


def test_fetch_rest_candles_paginates_unsigned_production_back_to_window_start():
    w_start = utc_ms("2022-03-01T00:00:00+00:00")
    h1 = w_start + 3_600_000
    h0 = w_start
    older = w_start - 3_600_000

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("x-simulated-trading") == "0"
        assert "ok-access-key" not in {k.lower() for k in request.headers}
        assert request.url.params["bar"] == "1H"
        cursor = int(request.url.params["after"])
        if cursor > h1:
            rows = [
                make_rest_1h_row(h1, "43000", "43100", "42900", "43050", "100"),
                make_rest_1h_row(h0, "42900", "43000", "42800", "42950", "120"),
            ]
        elif cursor == h0:
            rows = [make_rest_1h_row(older, "42800", "42900", "42700", "42850", "90")]
        else:
            rows = []
        return httpx.Response(200, json={"code": "0", "data": rows})

    with httpx.Client(base_url="https://www.okx.com", transport=httpx.MockTransport(respond)) as client:
        bundle = fetch_rest_candles(
            client,
            "BTC-USDT-SWAP",
            as_of_ms=h1 + 7_200_000,
            stop_before_ms=w_start,
            contract_size=Decimal("0.01"),
            sleep=lambda _: None,
        )
    assert bundle["termination"] == "reached_stop"
    assert [r["open_time_ms"] for r in bundle["rows"]] == [h1, h0, older]


def test_offline_candle_store_replay_and_checksum_verification(tmp_path):
    import hashlib
    import json

    as_of = utc_ms("2026-12-05T16:10:00+00:00")
    h0 = utc_ms("2026-12-05T15:00:00+00:00")
    d18 = utc_ms("2022-12-18T08:40:00+00:00")
    manifest_instruments = {}

    for inst_id, c_val in (("BTC-USDT-SWAP", "0.01"), ("ETH-USDT-SWAP", "0.1")):
        inst_dir = tmp_path / inst_id
        (inst_dir / "archives").mkdir(parents=True)

        r1h_pages = [
            {
                "index": 0,
                "params": {},
                "at": "2026-12-05T16:10:00+00:00",
                "sha256": "r0",
                "data": [make_rest_1h_row(h0, "42000", "42100", "41900", "42050", "60", ct_val=c_val)],
            }
        ]
        r1h_bytes = json.dumps(r1h_pages).encode("utf-8")
        r1h_path = inst_dir / "rest_1h_pages.json"
        r1h_path.write_bytes(r1h_bytes)

        d18_pages = [
            {
                "index": 0,
                "params": {},
                "at": "2026-12-05T16:10:00+00:00",
                "sha256": "m0",
                "data": [[str(d18), "16700", "16700", "16700", "16700", "0", "0", "0", "1"]],
            }
        ]
        d18_bytes = json.dumps(d18_pages).encode("utf-8")
        d18_path = inst_dir / "dec18_2022_1m_pages.json"
        d18_path.write_bytes(d18_bytes)

        m_rows = [
            (inst_id, "42000", "42100", "41900", "42050", "1", c_val, h0 + m * 60_000, "1")
            for m in range(60)
        ]
        zbytes = make_minute_zip(m_rows)
        zpath = inst_dir / "archives" / f"{inst_id}-candlesticks-2026-12.zip"
        zpath.write_bytes(zbytes)

        manifest_instruments[inst_id] = {
            "contract_size": c_val,
            "rest_1h": {
                "path": r1h_path.relative_to(tmp_path).as_posix(),
                "sha256": hashlib.sha256(r1h_bytes).hexdigest(),
                "termination": "reached_stop",
                "page_count": 1,
                "oldest": h0,
                "newest": h0,
            },
            "dec18_2022_1m": {
                "path": d18_path.relative_to(tmp_path).as_posix(),
                "sha256": hashlib.sha256(d18_bytes).hexdigest(),
                "termination": "reached_stop",
                "page_count": 1,
            },
            "archives": [
                {
                    "filename": zpath.name,
                    "url": f"https://static.okx.com/{zpath.name}",
                    "path": zpath.relative_to(tmp_path).as_posix(),
                    "retrieved_at": "2026-12-05T16:10:00+00:00",
                    "sha256": hashlib.sha256(zbytes).hexdigest(),
                    "size_bytes": len(zbytes),
                    "attempts": 1,
                }
            ],
        }

    store_doc = {
        "schema_version": 1,
        "as_of_ms": as_of,
        "window_start_ms": h0,
        "instruments": manifest_instruments,
    }
    (tmp_path / "manifest.json").write_text(json.dumps(store_doc), encoding="utf-8")

    loaded = acquire_or_load_candle_store(
        store=tmp_path,
        manifest_path=tmp_path / "manifest.json",
        discovery_path=None,
        window_start_ms=h0,
        offline=True,
    )
    report = build_candle_review_report(tmp_path, loaded, window_start_ms=h0)
    assert report["instruments"]["BTC-USDT-SWAP"]["valid"] is True
    assert report["instruments"]["BTC-USDT-SWAP"]["overlap"]["agreed_count"] == 1
    assert report["dec18_2022_merged_trading_halt"]["duration_minutes"] == 1

    (tmp_path / "ETH-USDT-SWAP" / "rest_1h_pages.json").write_bytes(b"tampered")
    with pytest.raises(ValueError, match="Checksum mismatch"):
        build_candle_review_report(tmp_path, loaded, window_start_ms=h0)

