import argparse
from pathlib import Path

import httpx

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
    args = parser.parse_args(argv)
    try:
        manifest = (assemble_snapshot(store=args.store, snapshot_id=args.snapshot) if args.command == "fetch"
                    else capture_instruments(args.store, args.snapshot))
    except (httpx.HTTPError, OSError, ValueError) as exc:
        parser.exit(1, f"Instrument capture failed: {exc}\n")
    print(f"Saved snapshot manifest to {manifest}")


if __name__ == "__main__":
    main()
