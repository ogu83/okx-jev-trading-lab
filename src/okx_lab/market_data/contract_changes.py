"""Resolve historical instrument terms from snapshot and official notice evidence."""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from .instruments import CONTRACT_FIELDS, INSTRUMENTS


def utc(value: str) -> datetime:
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("Evidence timestamps require a UTC offset")
    return stamp.astimezone(UTC)


def resolve_field(records: list[dict], at: str) -> dict:
    target = utc(at)
    anchors = {}
    for record in records:
        stamp = utc(record["time"])
        if record["kind"] not in {"snapshot", "effective", "announced"} or not record["source"]:
            raise ValueError("Invalid contract evidence")
        if record["kind"] == "announced":
            continue
        if stamp in anchors and anchors[stamp]["value"] != record["value"]:
            raise ValueError(f"Conflicting contract evidence at {stamp}")
        if stamp not in anchors or record["kind"] == "effective":
            anchors[stamp] = record
    previous = None
    for stamp, record in sorted(anchors.items()):
        if stamp <= target:
            previous = record
            continue
        if previous and utc(previous["time"]) < target:
            before = record["previous"] if record["kind"] == "effective" else record["value"]
            if before != previous["value"]:
                return {"value": None, "bounds": [previous["time"], record["time"]],
                        "sources": [previous["source"], record["source"]]}
        break
    if previous is None:
        return {"value": None, "reason": "No evidence at or before requested time"}
    return {"value": previous["value"], "since": previous["time"], "source": previous["source"]}


def historical_terms(manifests: list[Path], notices: list[dict], at: str) -> dict:
    evidence = {inst: {field: [] for field in CONTRACT_FIELDS} for inst in INSTRUMENTS}
    for path in manifests:
        manifest = json.loads(path.read_bytes())
        for inst, entry in manifest["instruments"].items():
            for field in CONTRACT_FIELDS:
                evidence[inst][field].append(dict(kind="snapshot", time=entry["retrieved_at"],
                    value=entry["terms"][field], source=f"{manifest['snapshot_id']}/{entry['path']}#{entry['sha256']}"))
    for notice in notices:
        link = urlsplit(notice["source"])
        if (notice["kind"] not in {"announced", "effective"} or link.scheme != "https"
                or not (link.hostname == "okx.com" or (link.hostname or "").endswith(".okx.com"))):
            raise ValueError("A notice needs a dated official source and confirmation status")
        utc(notice["observed_at"])
        if not isinstance(notice["previous"], str) or not isinstance(notice["value"], str):
            raise ValueError("Expected previous and new contract values")
        evidence[notice["inst_id"]][notice["field"]].append(notice)
    result = {}
    for inst, fields in evidence.items():
        terms = {field: resolve_field(records, at) for field, records in fields.items()}
        changes = []
        for field, records in fields.items():
            prior = None
            for row in sorted(records, key=lambda item: utc(item["time"])):
                if row["kind"] == "announced":
                    continue
                if row["kind"] == "effective":
                    changes.append({"field": field, **row})
                elif prior and prior["value"] != row["value"]:
                    changes.append({"field": field, "bounds": [prior["time"], row["time"]],
                                    "previous": prior["value"], "value": row["value"],
                                    "sources": [prior["source"], row["source"]]})
                prior = row
        result[inst] = {"terms": terms, "evidence": fields, "changes": changes,
                        "unresolved_unit_fields": [f for f in ("ctVal", "ctMult", "ctValCcy")
                                                   if not terms[f]["value"]]}
    return {"at": at, "instruments": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, action="append", required=True)
    parser.add_argument("--notices", type=Path, help="JSON array of sourced contract changes")
    parser.add_argument("--at", required=True)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    notices = json.loads(args.notices.read_bytes()) if args.notices else []
    report = historical_terms(args.manifest, notices, args.at)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
