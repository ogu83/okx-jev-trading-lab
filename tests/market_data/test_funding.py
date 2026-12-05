import io
import zipfile
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest

from okx_lab.market_data.funding import (
    DEFAULT_SCHEDULE_EXCEPTIONS,
    ScheduleException,
    ScheduleRule,
    acquire_or_load_funding_store,
    build_funding_review_report,
    download_archive_bytes,
    fetch_rest_funding,
    parse_archive_funding_zip,
    parse_realized_rate,
    parse_rest_funding_rows,
    reconcile_funding,
    three_month_cutoff_ms,
)


def utc_ms(iso: str) -> int:
    return int(datetime.fromisoformat(iso).astimezone(UTC).timestamp() * 1000)


def make_funding_zip(rows: list[tuple[str, str, int | str]], bom: bool = False) -> bytes:
    buf = io.BytesIO()
    lines = ["instrument_name,funding_rate,funding_time"]
    lines.extend(f"{inst},{rate},{ts}" for inst, rate, ts in rows)
    payload = ("\n".join(lines) + "\n").encode("utf-8-sig" if bom else "utf-8")
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("fundingrates.csv", payload)
    return buf.getvalue()


def test_parse_realized_rate_preserves_sign_zero_and_scientific_notation():
    assert parse_realized_rate("0.000125") == Decimal("0.000125")
    assert parse_realized_rate("-0.00010607226775") == Decimal("-0.00010607226775")
    assert parse_realized_rate("0") == Decimal("0")
    assert parse_realized_rate("-4.970281698E-7") == Decimal("-0.0000004970281698")

    for invalid in ("", "   ", "NaN", "Infinity", "-Infinity", "abc", None):
        with pytest.raises(ValueError):
            parse_realized_rate(invalid)  # type: ignore[arg-type]


def test_rest_parser_rejects_forecast_only_and_missing_realized_rates():
    t0 = utc_ms("2026-12-05T00:00:00+00:00")
    t1 = utc_ms("2026-12-05T08:00:00+00:00")
    t2 = utc_ms("2026-12-05T16:00:00+00:00")
    raw = [
        {
            "instId": "BTC-USDT-SWAP",
            "instType": "SWAP",
            "fundingTime": str(t0),
            "fundingRate": "-0.00005",
            "realizedRate": "-0.00005",
        },
        {
            "instId": "BTC-USDT-SWAP",
            "instType": "SWAP",
            "fundingTime": str(t1),
            "fundingRate": "0.00010",
            "realizedRate": "",
        },
        {
            "instId": "BTC-USDT-SWAP",
            "instType": "SWAP",
            "fundingTime": str(t2),
            "fundingRate": "",
            "realizedRate": "",
        },
    ]
    valid, defects = parse_rest_funding_rows(raw, "BTC-USDT-SWAP", source="rest:page-0")
    assert len(valid) == 1
    assert valid[0]["settlement_time_ms"] == t0
    assert valid[0]["realized_rate"] == Decimal("-0.00005")

    reasons = {(d["funding_time_ms"], d["reason"]) for d in defects}
    assert reasons == {
        (t1, "forecast_only"),
        (t2, "missing_realized_rate"),
    }


def test_archive_zip_filters_exact_instrument_and_handles_bom():
    t0 = utc_ms("2021-09-01T00:00:00+00:00")
    t1 = utc_ms("2021-09-01T08:00:00+00:00")
    zbytes = make_funding_zip(
        [
            ("BTC-USDT-SWAP", "0.0001", t0),
            ("ETH-USDT-SWAP", "-0.0002", t0),
            ("BTC-USDT-SWAP", "0", t1),
        ],
        bom=True,
    )
    parsed = parse_archive_funding_zip(zbytes, "BTC-USDT-SWAP", source="archive:2021-09.zip")
    assert parsed["matched_count"] == 2
    assert parsed["other_instrument_count"] == 1
    assert parsed["defects"] == []
    assert [r["realized_rate"] for r in parsed["rows"]] == [Decimal("0.0001"), Decimal("0")]


def test_overlap_collapses_scientific_notation_and_flags_rate_or_sign_conflicts():
    as_of = utc_ms("2026-12-05T15:00:00+00:00")
    t0 = utc_ms("2026-11-15T00:00:00+00:00")
    t1 = utc_ms("2026-11-15T08:00:00+00:00")
    t2 = utc_ms("2026-11-15T16:00:00+00:00")

    archive_zip = make_funding_zip(
        [
            ("BTC-USDT-SWAP", "-4.970281698E-7", t0),
            ("BTC-USDT-SWAP", "0.00010000", t1),
            ("BTC-USDT-SWAP", "-0.00005000", t2),
        ]
    )
    arch = parse_archive_funding_zip(archive_zip, "BTC-USDT-SWAP", "archive:2026-11.zip")["rows"]
    rest, rest_defects = parse_rest_funding_rows(
        [
            {"instId": "BTC-USDT-SWAP", "fundingTime": str(t0), "realizedRate": "-0.0000004970281698"},
            {"instId": "BTC-USDT-SWAP", "fundingTime": str(t1), "realizedRate": "0.00012000"},
            {"instId": "BTC-USDT-SWAP", "fundingTime": str(t2), "realizedRate": "0.00005000"},
        ],
        "BTC-USDT-SWAP",
        "rest:p0",
    )
    assert rest_defects == []

    result = reconcile_funding(
        inst_id="BTC-USDT-SWAP",
        archive_rows=arch,
        rest_rows=rest,
        as_of_ms=as_of,
        window_start_ms=t0,
        window_end_ms=t2 + 3_600_000,
    )
    # t0 collapses cleanly; t1 (magnitude mismatch) and t2 (sign mismatch) are conflicts.
    assert [r["scheduled_time_ms"] for r in result["rows"]] == [t0]
    assert result["rows"][0]["overlap_verified"] is True
    assert result["overlap"]["compared_count"] == 3
    assert result["overlap"]["agreed_count"] == 1
    assert result["overlap"]["conflict_count"] == 2
    assert result["overlap"]["sign_mismatch_count"] == 1
    conflict_slots = {c["scheduled_time_ms"]: c["sign_mismatch"] for c in result["conflicts"]}
    assert conflict_slots == {t1: False, t2: True}
    assert result["valid"] is False


def test_extra_rest_beyond_three_month_retention_is_cross_check_only():
    as_of = utc_ms("2026-12-05T14:56:19+00:00")
    cutoff = three_month_cutoff_ms(as_of)
    assert cutoff == utc_ms("2026-09-05T14:56:19+00:00")

    t_unbacked = utc_ms("2026-09-03T00:00:00+00:00")  # < cutoff, REST only -> must NOT become primary
    t_overlap_ok = utc_ms("2026-09-03T08:00:00+00:00")  # < cutoff, REST + archive agree -> cross-checked
    t_overlap_bad = utc_ms("2026-09-03T16:00:00+00:00")  # < cutoff, REST + archive disagree -> conflict!
    t_recent_rest = utc_ms("2026-12-05T08:00:00+00:00")  # >= cutoff, REST only -> primary allowed

    arch = parse_archive_funding_zip(
        make_funding_zip(
            [
                ("ETH-USDT-SWAP", "0.0001", t_overlap_ok),
                ("ETH-USDT-SWAP", "-0.0002", t_overlap_bad),
            ]
        ),
        "ETH-USDT-SWAP",
        "archive:2026-09.zip",
    )["rows"]
    rest, _ = parse_rest_funding_rows(
        [
            {"instId": "ETH-USDT-SWAP", "fundingTime": str(t_unbacked), "realizedRate": "0.0003"},
            {"instId": "ETH-USDT-SWAP", "fundingTime": str(t_overlap_ok), "realizedRate": "0.0001"},
            {"instId": "ETH-USDT-SWAP", "fundingTime": str(t_overlap_bad), "realizedRate": "0.0002"},
            {"instId": "ETH-USDT-SWAP", "fundingTime": str(t_recent_rest), "realizedRate": "-0.00004"},
        ],
        "ETH-USDT-SWAP",
        "rest:p0",
    )

    result = reconcile_funding(
        inst_id="ETH-USDT-SWAP",
        archive_rows=arch,
        rest_rows=rest,
        as_of_ms=as_of,
        window_start_ms=t_unbacked,
        window_end_ms=utc_ms("2026-09-04T00:00:00+00:00"),
    )
    published_slots = [r["scheduled_time_ms"] for r in result["rows"]]
    assert t_unbacked not in published_slots
    assert t_overlap_ok in published_slots
    assert t_recent_rest in published_slots
    assert [u["funding_time_ms"] for u in result["unbacked_extra_rest"]] == [t_unbacked]
    assert t_unbacked in result["missing_settlements"]
    assert [c["scheduled_time_ms"] for c in result["conflicts"]] == [t_overlap_bad]


def test_dated_interval_change_and_window_boundary_adjacent_events():
    # 8h schedule until 2025-06-01T00:00:00Z, then 4h schedule after an official OKX notice.
    as_of = utc_ms("2025-06-02T00:00:00+00:00")
    change_at = utc_ms("2025-06-01T00:00:00+00:00")
    rules = [
        ScheduleRule(effective_from_ms=0, interval_hours=8, source="https://www.okx.com/docs-v5/en/#funding"),
        ScheduleRule(
            effective_from_ms=change_at,
            interval_hours=4,
            source="https://www.okx.com/help/funding-interval-adjustment-2025-06-01",
        ),
    ]
    prev_adj = utc_ms("2025-05-31T08:00:00+00:00")
    w_start = utc_ms("2025-05-31T16:00:00+00:00")
    s_00 = utc_ms("2025-06-01T00:00:00+00:00")
    s_04 = utc_ms("2025-06-01T04:00:00+00:00")
    s_08 = utc_ms("2025-06-01T08:00:00+00:00")
    next_adj = utc_ms("2025-06-01T12:00:00+00:00")
    w_end = utc_ms("2025-06-01T12:00:00+00:00")  # half-open [w_start, w_end)

    arch = parse_archive_funding_zip(
        make_funding_zip(
            [
                ("BTC-USDT-SWAP", "0.0001", prev_adj),
                ("BTC-USDT-SWAP", "0.0001", w_start),
                ("BTC-USDT-SWAP", "0.0000", s_00),
                ("BTC-USDT-SWAP", "-0.0001", s_04),
                ("BTC-USDT-SWAP", "0.0002", s_08),
                ("BTC-USDT-SWAP", "0.0003", next_adj),
            ]
        ),
        "BTC-USDT-SWAP",
        "archive:fixture.zip",
    )["rows"]

    passing = reconcile_funding(
        inst_id="BTC-USDT-SWAP",
        archive_rows=arch,
        rest_rows=[],
        as_of_ms=as_of,
        window_start_ms=w_start,
        window_end_ms=w_end,
        schedule_rules=rules,
    )
    assert passing["valid"] is True
    assert passing["expected_count"] == 4
    assert passing["observed_in_window_count"] == 4
    assert passing["missing_settlements"] == []
    assert passing["boundary_evidence"]["adjacent_before"]["scheduled_time_ms"] == prev_adj
    assert passing["boundary_evidence"]["adjacent_after"]["scheduled_time_ms"] == next_adj

    # Drop the 04:00Z 4-hour slot -> must fail with missing settlement at s_04.
    missing_four_hour = [r for r in arch if r["funding_time_ms"] != s_04]
    failing = reconcile_funding(
        inst_id="BTC-USDT-SWAP",
        archive_rows=missing_four_hour,
        rest_rows=[],
        as_of_ms=as_of,
        window_start_ms=w_start,
        window_end_ms=w_end,
        schedule_rules=rules,
    )
    assert failing["valid"] is False
    assert failing["missing_settlements"] == [s_04]


def test_subminute_jitter_preserves_settlement_time_while_delayed_outage_settlement_is_flagged():
    as_of = utc_ms("2022-12-20T00:00:00+00:00")
    t_08_sched = utc_ms("2022-12-18T08:00:00+00:00")
    t_08_actual = utc_ms("2022-12-18T08:01:01+00:00")  # +61s execution jitter
    t_16_sched = utc_ms("2022-12-18T16:00:00+00:00")
    t_16_delayed = utc_ms("2022-12-18T18:54:00+00:00")  # +2h54m delayed settlement during outage
    t_00_sched = utc_ms("2022-12-19T00:00:00+00:00")
    t_00_actual = utc_ms("2022-12-19T00:00:01+00:00")  # +1s execution jitter

    arch = parse_archive_funding_zip(
        make_funding_zip(
            [
                ("ETH-USDT-SWAP", "0.0001", t_08_actual),
                ("ETH-USDT-SWAP", "-0.0002", t_16_delayed),
                ("ETH-USDT-SWAP", "0.00005", t_00_actual),
            ]
        ),
        "ETH-USDT-SWAP",
        "archive:2022-12.zip",
    )["rows"]

    # Without a documented schedule exception, +2h54m delayed settlement is flagged as missing + off-schedule.
    unevidenced = reconcile_funding(
        inst_id="ETH-USDT-SWAP",
        archive_rows=arch,
        rest_rows=[],
        as_of_ms=as_of,
        window_start_ms=t_08_sched,
        window_end_ms=utc_ms("2022-12-19T01:00:00+00:00"),
        schedule_exceptions=(),
    )
    by_slot = {r["scheduled_time_ms"]: r for r in unevidenced["rows"]}
    assert by_slot[t_08_sched]["settlement_time_ms"] == t_08_actual
    assert by_slot[t_08_sched]["execution_offset_ms"] == 61_000
    assert by_slot[t_00_sched]["settlement_time_ms"] == t_00_actual
    assert by_slot[t_00_sched]["execution_offset_ms"] == 1_000
    assert unevidenced["missing_settlements"] == [t_16_sched]
    assert [o["settlement_time_ms"] for o in unevidenced["off_schedule_settlements"]] == [t_16_delayed]
    assert unevidenced["valid"] is False

    # With the documented OKX Alibaba Cloud HK schedule exception, 18:54Z is a valid realized event at its actual time.
    evidenced = reconcile_funding(
        inst_id="ETH-USDT-SWAP",
        archive_rows=arch,
        rest_rows=[],
        as_of_ms=as_of,
        window_start_ms=t_08_sched,
        window_end_ms=utc_ms("2022-12-19T01:00:00+00:00"),
        schedule_exceptions=DEFAULT_SCHEDULE_EXCEPTIONS,
    )
    assert evidenced["valid"] is True
    assert evidenced["missing_settlements"] == []
    assert evidenced["off_schedule_settlements"] == []
    ev_slot = {r["scheduled_time_ms"]: r for r in evidenced["rows"]}[t_16_sched]
    assert ev_slot["settlement_time_ms"] == t_16_delayed
    assert ev_slot["realized_rate"] == Decimal("-0.0002")
    assert ev_slot["schedule_exception_source"] == "https://www.okx.com/support/hc/en-us/articles/11552626661901"
    assert evidenced["applied_schedule_exceptions"][0]["outage_budget_ms"] == 0

    with pytest.raises(ValueError):
        reconcile_funding(
            inst_id="ETH-USDT-SWAP",
            archive_rows=arch,
            rest_rows=[],
            as_of_ms=as_of,
            window_start_ms=t_08_sched,
            window_end_ms=utc_ms("2022-12-19T01:00:00+00:00"),
            schedule_exceptions=[
                ScheduleException(
                    scheduled_time_ms=t_16_sched,
                    actual_settlement_time_ms=t_16_delayed,
                    inst_ids=("ETH-USDT-SWAP",),
                    source="",
                    reason="missing source URL",
                )
            ],
        )


def test_unverifiable_schedule_rule_is_rejected():
    t0 = utc_ms("2024-01-01T00:00:00+00:00")
    with pytest.raises(ValueError):
        reconcile_funding(
            inst_id="BTC-USDT-SWAP",
            archive_rows=[],
            rest_rows=[],
            as_of_ms=t0 + 86_400_000,
            window_start_ms=t0,
            window_end_ms=t0 + 28_800_000,
            schedule_rules=[ScheduleRule(effective_from_ms=0, interval_hours=5, source="")],
        )


def test_unsigned_production_transport_for_rest_pagination_and_archive_download():
    t1 = utc_ms("2026-12-05T16:00:00+00:00")
    t0 = utc_ms("2026-12-05T08:00:00+00:00")
    zip_payload = make_funding_zip([("BTC-USDT-SWAP", "0.0001", t0)])
    delays: list[int] = []
    seen_requests: list[tuple[str, dict[str, str]]] = []
    zip_attempts = iter([429, 200])

    def respond(request: httpx.Request) -> httpx.Response:
        assert "ok-access-key" not in {k.lower() for k in request.headers}
        assert request.headers.get("x-simulated-trading") == "0"
        seen_requests.append((request.url.path, dict(request.url.params)))
        if request.url.path == "/api/v5/public/funding-rate-history":
            cursor = int(request.url.params["after"])
            if cursor > t1:
                data = [
                    {"instId": "BTC-USDT-SWAP", "fundingTime": str(t1), "realizedRate": "0.0002"},
                    {"instId": "BTC-USDT-SWAP", "fundingTime": str(t0), "realizedRate": "0.0001"},
                ]
            else:
                data = []
            return httpx.Response(200, json={"code": "0", "data": data})
        status = next(zip_attempts)
        if status != 200:
            return httpx.Response(status)
        return httpx.Response(200, content=zip_payload)

    with httpx.Client(base_url="https://www.okx.com", transport=httpx.MockTransport(respond)) as client:
        rest_bundle = fetch_rest_funding(client, "BTC-USDT-SWAP", t1 + 1000, sleep=delays.append)
        dl = download_archive_bytes(
            client,
            "https://static.okx.com/cdn/okex/traderecords/swaprates/monthly/202612/BTC-USDT-SWAP-fundingrates-2026-12.zip",
            sleep=delays.append,
        )

    assert rest_bundle["termination"] == "empty"
    assert len(rest_bundle["rows"]) == 2
    assert dl["attempts"] == 2
    assert dl["content"] == zip_payload
    assert delays == [1]
    assert len(seen_requests) == 4


def test_offline_store_verification_detects_checksum_tampering(tmp_path):
    import hashlib
    import json

    as_of = utc_ms("2026-12-05T15:00:00+00:00")
    t0 = utc_ms("2026-12-05T08:00:00+00:00")
    manifest_instruments = {}

    for inst_id in ("BTC-USDT-SWAP", "ETH-USDT-SWAP"):
        inst_dir = tmp_path / inst_id
        (inst_dir / "archives").mkdir(parents=True)
        zbytes = make_funding_zip([(inst_id, "0.0001", t0)])
        zpath = inst_dir / "archives" / f"{inst_id}-fundingrates-2026-12.zip"
        zpath.write_bytes(zbytes)
        zsha = hashlib.sha256(zbytes).hexdigest()

        page_data = [{"instId": inst_id, "fundingTime": str(t0), "realizedRate": "0.0001"}]
        raw_pages = [{"index": 0, "params": {}, "at": "2026-12-05T15:00:00+00:00", "sha256": "p0", "data": page_data}]
        rbytes = json.dumps(raw_pages).encode("utf-8")
        rpath = inst_dir / "rest_pages.json"
        rpath.write_bytes(rbytes)

        manifest_instruments[inst_id] = {
            "rest": {
                "path": rpath.relative_to(tmp_path).as_posix(),
                "sha256": hashlib.sha256(rbytes).hexdigest(),
                "termination": "empty",
                "oldest": t0,
                "newest": t0,
                "pages": [],
            },
            "archives": [
                {
                    "filename": zpath.name,
                    "url": f"https://static.okx.com/{zpath.name}",
                    "path": zpath.relative_to(tmp_path).as_posix(),
                    "retrieved_at": "2026-12-05T15:00:00+00:00",
                    "sha256": zsha,
                    "size_bytes": len(zbytes),
                    "attempts": 1,
                }
            ],
        }

    manifest = {"schema_version": 1, "as_of_ms": as_of, "instruments": manifest_instruments}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    loaded = acquire_or_load_funding_store(store=tmp_path, discovery_path=None, offline=True)
    report = build_funding_review_report(tmp_path, loaded, window_start_ms=t0)
    assert report["instruments"]["BTC-USDT-SWAP"]["overlap"]["agreed_count"] == 1
    assert report["instruments"]["ETH-USDT-SWAP"]["from_window_start"]["valid"] is True

    # Tamper with an archive file and verify offline rebuild rejects the corrupted checksum.
    (tmp_path / "BTC-USDT-SWAP" / "archives" / "BTC-USDT-SWAP-fundingrates-2026-12.zip").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="Checksum mismatch"):
        build_funding_review_report(tmp_path, loaded, window_start_ms=t0)

