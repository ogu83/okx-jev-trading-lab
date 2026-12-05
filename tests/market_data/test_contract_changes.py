from datetime import UTC, datetime

import pytest

from okx_lab.market_data.contract_changes import resolve_field


def date(day):
    return datetime(2026, 1, day, tzinfo=UTC).isoformat()


def evidence(day, value, kind="snapshot", **extra):
    return dict(time=date(day), value=value, kind=kind, source=f"evidence-{day}", **extra)


def test_confirmed_change_and_announced_change():
    records = [evidence(1, "1"), evidence(3, "2", "effective", previous="1"),
               evidence(4, "3", "announced"), evidence(6, "2")]
    assert resolve_field(records, date(2))["value"] == "1"
    assert resolve_field(records, date(3))["value"] == "2"
    assert resolve_field(records, date(4))["value"] == "2"


def test_uncertain_change_and_unknown_past():
    records = [evidence(2, "1"), evidence(5, "2")]
    result = resolve_field(records, date(3))
    assert result["value"] is None
    assert result["bounds"] == [date(2), date(5)]
    assert resolve_field(records, date(1))["value"] is None
    assert resolve_field(records, date(5))["value"] == "2"


def test_conflicting_observations_rejected():
    with pytest.raises(ValueError, match="Conflicting"):
        resolve_field([evidence(1, "1"), evidence(1, "2")], date(1))


def test_historical_report_keeps_sources_and_unresolved_units(tmp_path):
    import json
    from okx_lab.market_data.contract_changes import historical_terms
    from okx_lab.market_data.instruments import CONTRACT_FIELDS

    inst = "BTC-USDT-SWAP"
    def manifest(day, multiplier):
        terms = dict.fromkeys(CONTRACT_FIELDS, "1")
        terms["ctMult"] = multiplier
        entry = dict(terms=terms, retrieved_at=date(day), path="raw.json", sha256=str(day))
        path = tmp_path / str(day)
        path.write_text(json.dumps(dict(snapshot_id=str(day), instruments={inst: entry})))
        return path

    files = [manifest(2, "1"), manifest(5, "2")]
    notice = dict(kind="effective", field="tickSz", inst_id=inst, previous="1", value="0.1",
                  observed_at=date(3), time=date(4), source="https://www.okx.com/help/example")
    result = historical_terms(files, [notice], date(4))["instruments"][inst]
    assert "ctMult" in result["unresolved_unit_fields"]
    assert result["terms"]["tickSz"]["value"] == "0.1"
    assert any(change.get("bounds") == [date(2), date(5)] for change in result["changes"])
    assert notice in result["evidence"]["tickSz"]
