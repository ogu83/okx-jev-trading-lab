import argparse
from pathlib import Path

import httpx

from .coverage import verify
from .snapshot import assemble_snapshot
from .instruments import capture_instruments


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m okx_lab.market_data")
    commands = parser.add_subparsers(dest="command", required=True)
    fetch = commands.add_parser("fetch", help="Assemble the full Stage 0 market-data snapshot")
    fetch.add_argument("--window", choices=["longest-common"], default="longest-common",
                       help="History selection for Stage 0. Instrument definitions are point-in-time.")
    fetch.add_argument("--snapshot", required=True, help="Name for this snapshot")
    fetch.add_argument("--store", type=Path, required=True, help="Local evidence directory")
    instruments = commands.add_parser("instruments", help="Capture only instrument metadata")
    instruments.add_argument("--store", required=True, type=Path)
    instruments.add_argument("--snapshot", required=True)
    check = commands.add_parser("verify", help="Verify a frozen snapshot offline")
    check.add_argument("--snapshot", required=True)
    check.add_argument("--store", required=True, type=Path)
    check.add_argument("--report", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.command == "verify":
        if not verify(args.store, args.snapshot, args.report):
            parser.exit(1, f"Stage 0 FAIL: {args.report}\n")
        print(f"Stage 0 PASS: {args.report}")
        return
    try:
        manifest = (assemble_snapshot(store=args.store, snapshot_id=args.snapshot) if args.command == "fetch"
                    else capture_instruments(args.store, args.snapshot))
    except (httpx.HTTPError, OSError, ValueError) as exc:
        parser.exit(1, f"Instrument capture failed: {exc}\n")
    print(f"Saved snapshot manifest to {manifest}")


if __name__ == "__main__":
    main()
