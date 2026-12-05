"""Inventory public OKX REST retention and monthly files before bulk acquisition."""

import argparse
import calendar
import json
import time
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

from okx.PublicData import PublicAPI

from .instruments import INSTRUMENTS
from .sources import read_public

HOUR = 3_600_000
CANDLES = "/api/v5/market/history-candles"
FUNDING = "/api/v5/public/funding-rate-history"
OI = "/api/v5/rubik/stat/contracts/open-interest-history"
CATALOG = "/api/v5/public/market-data-history"


def get_page(client, path, params, sleep=time.sleep):
    page, _ = read_public(client, path, params, sleep)
    return page


def page_summary(read, path, params, funding=False):
    page = dict(read(path, params))
    rows = page.pop("data", [])
    try:
        stamps = [int(row["fundingTime"] if funding else row[0]) for row in rows]
    except (KeyError, IndexError, ValueError, TypeError) as exc:
        page["error"] = f"Invalid timestamps: {exc}"
        stamps = []
    return dict(page, count=len(rows), oldest=min(stamps, default=None),
                newest=max(stamps, default=None))


def probe_history(read, series, inst_id, now):
    funding = series == "funding"
    path, cursor = (FUNDING, "after") if funding else (OI, "end")
    params = {"instId": inst_id, "limit": "400" if funding else "100"}
    if not funding:
        params["period"] = "1H"
    if funding:
        end = datetime.fromtimestamp(now / 1000, UTC)
        year, month_index = divmod(end.year * 12 + end.month - 4, 12)
        month = month_index + 1
        day = min(end.day, calendar.monthrange(year, month)[1])
        boundary = int(end.replace(year=year, month=month, day=day).timestamp() * 1000)
    else:
        boundary = now - 1440 * HOUR
    boundary_probes = {
        side: page_summary(read, path, {**params, cursor: str(boundary + offset)}, funding)
        for side, offset in (("inside", 24 * HOUR), ("outside", -24 * HOUR))
    }
    params[cursor] = str(now)
    pages = []
    oldest = None
    while True:
        page = page_summary(read, path, params, funding)
        pages.append(page)
        if "error" in page or page["oldest"] is None:
            termination = "inconclusive" if "error" in page else "empty"
            break
        if oldest is not None and page["oldest"] >= oldest:
            termination = "repeated_page"
            break
        oldest = page["oldest"]
        params = {**params, cursor: str(oldest)}
    return {"boundary_probes": boundary_probes, "pages": pages, "page_count": len(pages), "termination": termination,
            "oldest": oldest, "newest": pages[0]["newest"]}


def archive_listing(read, inst_id, module, begin, end):
    params = dict(module=module, instType="SWAP", instFamilyList=inst_id.removesuffix("-SWAP"),
                  dateAggrType="monthly", begin=str(begin), end=str(end))
    page = dict(read(CATALOG, params))
    files = []
    for group in page.pop("data", []):
        for detail in group["details"]:
            for item in detail["groupDetails"]:
                if item["filename"].startswith(inst_id + "-"):
                    files.append(item)
    return dict(page, files=files)


def candle_probes(read, inst_id, listing, now):
    params = {"bar": "1H", "instId": inst_id, "limit": "1"}
    def probe(bound):
        return page_summary(read, CANDLES, {**params, "after": str(bound)})
    recent = probe(now // HOUR * HOUR)
    march = probe(1646092800000 + HOUR)
    pages = [recent, march]
    # Find the first nonempty earlier-than query on the hourly grid.
    low, high = listing // HOUR, now // HOUR
    while low < high and "error" not in recent:
        middle = (low + high) // 2
        page = probe(middle * HOUR)
        pages.append(page)
        if "error" in page:
            return {"pages": pages, "boundary": "inconclusive"}
        if page["count"]:
            high = middle
        else:
            low = middle + 1
    edge = probe(low * HOUR)
    pages.append(edge)
    return {"pages": pages, "oldest": edge["oldest"], "newest": recent["newest"],
            "boundary": "observed" if edge["count"] and "error" not in recent else "inconclusive"}


def inventory(read, manifest, now):
    instruments = {}
    for inst_id in INSTRUMENTS:
        listing = int(manifest["instruments"][inst_id]["terms"]["listTime"])
        archives = []
        start = datetime.fromtimestamp(listing / 1000, UTC).replace(
            day=1, hour=0, minute=0, second=0, microsecond=0)
        while int(start.timestamp() * 1000) < now:
            month = start.month - 1 + 9
            stop = start.replace(year=start.year + month // 12, month=month % 12 + 1)
            for module in ("1", "2", "3"):
                archives.append(archive_listing(read, inst_id, module, int(start.timestamp()*1000),
                                                min(now, int(stop.timestamp()*1000) - 1)))
            start = stop
        instruments[inst_id] = {
            "candles": candle_probes(read, inst_id, listing, now),
            "funding": probe_history(read, "funding", inst_id, now),
            "oi": probe_history(read, "oi", inst_id, now), "archives": archives,
            "fallback": {"candles": ["monthly minute candles", "validated tick trades"],
                         "funding": "monthly realized funding", "oi": "no listed archive module"},
        }
    return {"as_of_ms": now, "snapshot_id": manifest["snapshot_id"], "instruments": instruments}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_bytes())
    with PublicAPI(flag="0") as client:
        report = inventory(partial(get_page, client), manifest, int(time.time() * 1000))
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
