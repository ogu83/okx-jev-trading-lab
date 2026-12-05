import hashlib
import io
import json
import zipfile
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pyarrow.parquet as pq
import pytest

from okx_lab.market_data.snapshot import assemble_snapshot


def utc_ms(iso: str) -> int:
    return int(datetime.fromisoformat(iso).astimezone(UTC).timestamp() * 1000)


def _zip_bytes(filename: str, lines: list[str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(zipfile.ZipInfo(filename), ("\n".join(lines) + "\n").encode("utf-8"))
    return buf.getvalue()


def build_mock_okx_transport(
    *,
    window_start_ms: int,
    as_of_ms: int,
    fail_on_nth_candle_zip: int | None = None,
):
    hour = 3_600_000
    minute = 60_000
    window_end_ms = (as_of_ms // hour) * hour
    state = {"candle_zip_downloads": 0, "requests": []}

    inst_payloads = {}
    for inst_id, c_val, ccy in (("BTC-USDT-SWAP", "0.01", "BTC"), ("ETH-USDT-SWAP", "0.1", "ETH")):
        inst_payloads[inst_id] = (
            json.dumps(
                {
                    "code": "0",
                    "data": [
                        {
                            "instType": "SWAP",
                            "instId": inst_id,
                            "ctVal": c_val,
                            "ctMult": "1",
                            "tickSz": "0.1",
                            "lotSz": "0.01",
                            "listTime": str(window_start_ms - 30 * 24 * hour),
                            "ctValCcy": ccy,
                        }
                    ],
                }
            )
            + "\n"
        ).encode("utf-8")

    # Build hourly candles covering [window_start_ms - hour, window_end_ms)
    candle_1h_by_inst = {}
    candle_zip_by_inst = {}
    funding_zip_by_inst = {}
    funding_rest_by_inst = {}
    oi_by_inst = {}

    for inst_id, c_val in (("BTC-USDT-SWAP", Decimal("0.01")), ("ETH-USDT-SWAP", Decimal("0.1"))):
        rows_1h = []
        for ts in range(window_end_ms - hour, window_start_ms - 2 * hour, -hour):
            vol = Decimal("60")
            rows_1h.append([str(ts), "40000", "40100", "39900", "40050", str(vol), str(vol * c_val), "24000", "1"])
        candle_1h_by_inst[inst_id] = rows_1h

        # One complete overlap hour in archive minutes
        m_lines = ["instrument_name,open,high,low,close,vol,vol_ccy,vol_quote,open_time,confirm"]
        h_target = window_end_ms - hour
        for m in range(60):
            ts_m = h_target + m * minute
            o = "40000" if m == 0 else "40020"
            hi = "40100" if m in (10, 59) else "40040"
            lo = "39900" if m == 20 else "39990"
            cl = "40050" if m == 59 else "40020"
            m_lines.append(f"{inst_id},{o},{hi},{lo},{cl},1,{c_val},400,{ts_m},1")
        candle_zip_by_inst[inst_id] = _zip_bytes(f"{inst_id}-candlesticks-2026-11.csv", m_lines)

        # Scheduled 8h funding settlements across [window_start_ms - 8h, window_end_ms]
        first_slot = ((window_start_ms - 8 * hour) // (8 * hour)) * (8 * hour)
        f_lines = ["instrument_name,funding_rate,funding_time"]
        f_rest = []
        for slot in range(first_slot, window_end_ms + 1, 8 * hour):
            f_lines.append(f"{inst_id},0.0001,{slot}")
            f_rest.append(
                {"instId": inst_id, "instType": "SWAP", "fundingTime": str(slot), "realizedRate": "0.0001"}
            )
        funding_zip_by_inst[inst_id] = _zip_bytes(f"{inst_id}-fundingrates-2026-11.csv", f_lines)
        funding_rest_by_inst[inst_id] = list(reversed(f_rest))

        oi_by_inst[inst_id] = [
            [str(ts), "1000", str(Decimal("1000") * c_val), "400000"]
            for ts in range(window_end_ms - hour, window_start_ms - hour, -hour)
        ]

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("x-simulated-trading") == "0"
        assert "ok-access-key" not in {k.lower() for k in request.headers}
        state["requests"].append(str(request.url))
        path = request.url.path
        params = dict(request.url.params)

        if path == "/api/v5/public/instruments":
            return httpx.Response(200, content=inst_payloads[params["instId"]])

        if path == "/api/v5/market/history-candles":
            inst_id = params["instId"]
            bar = params["bar"]
            cursor = int(params["after"])
            if bar == "1m":
                # Dec 18, 2022 probe: return empty when outside fixture range
                return httpx.Response(200, json={"code": "0", "data": []})
            older = [r for r in candle_1h_by_inst[inst_id] if int(r[0]) < cursor][:300]
            return httpx.Response(200, json={"code": "0", "data": older})

        if path == "/api/v5/public/funding-rate-history":
            inst_id = params["instId"]
            cursor = int(params["after"])
            older = [r for r in funding_rest_by_inst[inst_id] if int(r["fundingTime"]) < cursor][:400]
            return httpx.Response(200, json={"code": "0", "data": older})

        if path == "/api/v5/rubik/stat/contracts/open-interest-history":
            inst_id = params["instId"]
            cursor = int(params["end"])
            older = [r for r in oi_by_inst[inst_id] if int(r[0]) < cursor][:100]
            return httpx.Response(200, json={"code": "0", "data": older})

        if path == "/api/v5/public/market-data-history":
            module = params["module"]
            fam = params["instFamilyList"]
            inst_id = f"{fam}-SWAP"
            begin = int(params["begin"])
            if module == "4":
                return httpx.Response(400, json={"code": "51000", "msg": "Invalid module", "data": []})
            # Emit one monthly file only on the latest catalog chunk so duplicates aren't endless
            if begin + 9 * 31 * 24 * hour < as_of_ms:
                return httpx.Response(200, json={"code": "0", "data": []})
            if module == "2":
                fname = f"{inst_id}-candlesticks-2026-11.zip"
                url = f"https://static.okx.com/cdn/candlesticks/{fname}"
            elif module == "3":
                fname = f"{inst_id}-fundingrates-2026-11.zip"
                url = f"https://static.okx.com/cdn/swaprates/{fname}"
            else:
                return httpx.Response(200, json={"code": "0", "data": []})
            return httpx.Response(
                200,
                json={
                    "code": "0",
                    "data": [{"details": [{"groupDetails": [{"filename": fname, "url": url, "dateTs": str(begin)}]}]}],
                },
            )

        if path.startswith("/cdn/candlesticks/"):
            state["candle_zip_downloads"] += 1
            if fail_on_nth_candle_zip and state["candle_zip_downloads"] == fail_on_nth_candle_zip:
                return httpx.Response(404)
            inst_id = "BTC-USDT-SWAP" if "BTC-USDT-SWAP" in path else "ETH-USDT-SWAP"
            return httpx.Response(200, content=candle_zip_by_inst[inst_id])

        if path.startswith("/cdn/swaprates/"):
            inst_id = "BTC-USDT-SWAP" if "BTC-USDT-SWAP" in path else "ETH-USDT-SWAP"
            return httpx.Response(200, content=funding_zip_by_inst[inst_id])

        raise AssertionError(f"Unexpected mock URL: {request.url}")

    return httpx.MockTransport(handler), state


def test_snapshot_repeats_identically_and_separates_file_and_canonical_digests(tmp_path: Path):
    w_start = utc_ms("2026-11-29T00:00:00+00:00")
    as_of = utc_ms("2026-11-30T16:25:00+00:00")

    for snap_id in ("run-a", "run-b"):
        transport, _ = build_mock_okx_transport(window_start_ms=w_start, as_of_ms=as_of)
        with (
            httpx.Client(base_url="https://www.okx.com", transport=transport) as okx_client,
            httpx.Client(base_url="https://static.okx.com", transport=transport) as cdn_client,
        ):
            assemble_snapshot(
                store=tmp_path,
                snapshot_id=snap_id,
                as_of_ms=as_of,
                window_start_ms=w_start,
                okx_client=okx_client,
                cdn_client=cdn_client,
                sleep=lambda _: None,
            )

    dir_a = tmp_path / "snapshots" / "run-a"
    dir_b = tmp_path / "snapshots" / "run-b"
    man_a = json.loads((dir_a / "manifest.json").read_bytes())
    man_b = json.loads((dir_b / "manifest.json").read_bytes())

    assert man_a["as_of_ms"] == as_of
    assert man_a["frozen_window_end_ms"] == utc_ms("2026-11-30T16:00:00+00:00")
    assert man_a["window_start_ms"] == w_start

    # Repeated identical inputs produce identical canonical digests and Parquet tables!
    assert man_a["digests"] == man_b["digests"]
    for key in man_a["digests"]:
        assert key.endswith("_canonical_sha256") or key.endswith("_file_sha256")

    # Every file_sha256 in manifest matches actual bytes on disk!
    outages_bytes = (dir_a / man_a["evidence"]["outages"]["path"]).read_bytes()
    assert man_a["evidence"]["outages"]["file_sha256"] == hashlib.sha256(outages_bytes).hexdigest()
    assert man_a["evidence"]["outages"]["outage_list_canonical_sha256"] != man_a["evidence"]["outages"]["file_sha256"]

    for series_name in ("candles", "funding", "open_interest"):
        entry = man_a["series"][series_name]
        p_bytes = (dir_a / entry["path"]).read_bytes()
        assert entry["file_sha256"] == hashlib.sha256(p_bytes).hexdigest()
        tbl_a = pq.read_table(dir_a / entry["path"]).to_pylist()
        tbl_b = pq.read_table(dir_b / entry["path"]).to_pylist()
        assert tbl_a == tbl_b


def test_interrupted_acquisition_resumes_same_as_of_and_preserves_prior_snapshot(tmp_path: Path):
    w_start = utc_ms("2026-11-29T00:00:00+00:00")
    as_of_prior = utc_ms("2026-11-30T08:15:00+00:00")
    as_of_resumed = utc_ms("2026-11-30T16:45:00+00:00")

    # 1. Publish a valid prior snapshot ("baseline") first.
    t_prior, _ = build_mock_okx_transport(window_start_ms=w_start, as_of_ms=as_of_prior)
    with (
        httpx.Client(base_url="https://www.okx.com", transport=t_prior) as okx_client,
        httpx.Client(base_url="https://static.okx.com", transport=t_prior) as cdn_client,
    ):
        assemble_snapshot(
            store=tmp_path,
            snapshot_id="baseline",
            as_of_ms=as_of_prior,
            window_start_ms=w_start,
            okx_client=okx_client,
            cdn_client=cdn_client,
            sleep=lambda _: None,
        )
    baseline_manifest_bytes = (tmp_path / "snapshots" / "baseline" / "manifest.json").read_bytes()

    # 2. Start "candidate" snapshot that fails midway on the 2nd candle archive ZIP (ETH).
    t_fail, fail_state = build_mock_okx_transport(
        window_start_ms=w_start,
        as_of_ms=as_of_resumed,
        fail_on_nth_candle_zip=2,
    )
    with (
        httpx.Client(base_url="https://www.okx.com", transport=t_fail) as okx_client,
        httpx.Client(base_url="https://static.okx.com", transport=t_fail) as cdn_client,
    ):
        with pytest.raises(ValueError):
            assemble_snapshot(
                store=tmp_path,
                snapshot_id="candidate",
                as_of_ms=as_of_resumed,
                window_start_ms=w_start,
                okx_client=okx_client,
                cdn_client=cdn_client,
                sleep=lambda _: None,
            )

    # Prior baseline snapshot remains completely untouched, and candidate is NOT published yet,
    # while .incomplete-candidate staging directory preserves frozen identity & already-fetched BTC ZIP!
    assert (tmp_path / "snapshots" / "baseline" / "manifest.json").read_bytes() == baseline_manifest_bytes
    assert not (tmp_path / "snapshots" / "candidate").exists()
    assert (tmp_path / "snapshots" / ".incomplete-candidate" / "state.json").is_file()
    assert fail_state["candle_zip_downloads"] == 2

    # 3. Resume "candidate" passing a DIFFERENT clock value -> must keep the original frozen as_of_resumed
    #    and only download the missing ETH candle ZIP (1 download instead of 2)!
    t_resume, resume_state = build_mock_okx_transport(
        window_start_ms=w_start,
        as_of_ms=as_of_resumed,
    )
    with (
        httpx.Client(base_url="https://www.okx.com", transport=t_resume) as okx_client,
        httpx.Client(base_url="https://static.okx.com", transport=t_resume) as cdn_client,
    ):
        manifest_path = assemble_snapshot(
            store=tmp_path,
            snapshot_id="candidate",
            as_of_ms=as_of_resumed + 999_999,  # ignored on resume because state.json froze as_of_resumed!
            window_start_ms=w_start,
            okx_client=okx_client,
            cdn_client=cdn_client,
            sleep=lambda _: None,
        )

    assert manifest_path.is_file()
    assert not (tmp_path / "snapshots" / ".incomplete-candidate").exists()
    resumed_man = json.loads(manifest_path.read_bytes())
    assert resumed_man["as_of_ms"] == as_of_resumed
    assert resume_state["candle_zip_downloads"] == 1
    assert (tmp_path / "snapshots" / "baseline" / "manifest.json").read_bytes() == baseline_manifest_bytes
