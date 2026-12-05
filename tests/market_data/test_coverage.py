import json
from pathlib import Path

import httpx
import pytest

from okx_lab.market_data.coverage import grid_summary, spans_three_years, verify
from okx_lab.market_data.discovery import HOUR
from okx_lab.market_data.snapshot import assemble_snapshot
from test_snapshot import build_mock_okx_transport, utc_ms


@pytest.mark.parametrize(("start", "end", "expected"), [
    ("2023-03-01", "2026-03-01", True),
    ("2023-03-01", "2026-02-28T23:00", False),
    ("2022-03-01", "2026-12-01", True),
    ("2024-02-29", "2027-02-28", True),
])
def test_calendar_minimum(start, end, expected):
    from datetime import UTC, datetime
    def stamp(text):
        return int(datetime.fromisoformat(text).replace(tzinfo=UTC).timestamp() * 1000)
    assert spans_three_years(stamp(start), stamp(end)) is expected


@pytest.mark.parametrize("missing_index", [0, 3000])
def test_later_instrument_start_or_internal_gap_does_not_shorten_window(missing_index):
    expected = set(range(0, 366 * 24 * 3 * HOUR, HOUR))
    missing = missing_index * HOUR
    result = grid_summary(sorted(expected - {missing}), expected)
    assert result["expected"] == len(expected)
    assert result["missing_ms"] == [missing]


def test_snapshot_verifies_offline_twice_and_detects_file_damage(tmp_path: Path, monkeypatch):
    start = utc_ms("2026-11-29T00:00:00+00:00")
    as_of = utc_ms("2026-11-30T16:25:00+00:00")
    transport, _ = build_mock_okx_transport(window_start_ms=start, as_of_ms=as_of)
    with httpx.Client(base_url="https://www.okx.com", transport=transport) as client:
        path = assemble_snapshot(store=tmp_path, snapshot_id="fixture", as_of_ms=as_of,
                                 window_start_ms=start, okx_client=client, cdn_client=client)
    def deny(*args, **kwargs):
        pytest.fail("Offline verifier attempted a request")
    monkeypatch.setattr(httpx.Client, "send", deny)
    report = tmp_path / "report.json"
    assert not verify(tmp_path, "fixture", report)
    original = report.read_bytes()
    assert json.loads(original)["failure_reasons"] == ["common window below three calendar years"]
    assert not verify(tmp_path, "fixture", report)
    assert report.read_bytes() == original
    (path.parent / "evidence" / "outages.json").write_bytes(b"{}")
    assert not verify(tmp_path, "fixture", report)
    assert "SHA-256 mismatch" in json.loads(report.read_bytes())["failure_reasons"][0]
