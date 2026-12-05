import argparse
from pathlib import Path

import httpx

from .instruments import capture_instruments


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m okx_lab.market_data")
    commands = parser.add_subparsers(dest="command", required=True)
    fetch = commands.add_parser("fetch", help="Capture current production instrument definitions")
    fetch.add_argument("--window", choices=["longest-common"], default="longest-common",
                       help="History selection for Stage 0. Instrument definitions are point-in-time.")
    fetch.add_argument("--snapshot", required=True, help="Name for this snapshot")
    fetch.add_argument("--store", type=Path, required=True, help="Local evidence directory")
    args = parser.parse_args(argv)
    try:
        manifest = capture_instruments(args.store, args.snapshot)
    except (httpx.HTTPError, OSError, ValueError) as exc:
        parser.exit(1, f"Instrument capture failed: {exc}\n")
    print(f"Saved BTC and ETH instrument metadata to {manifest}")


if __name__ == "__main__":
    main()
