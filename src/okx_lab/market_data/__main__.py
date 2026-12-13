import argparse
from pathlib import Path

import httpx

from .coverage import verify
from .snapshot import assemble_snapshot
from .instruments import capture_instruments
from .spot import build_snapshot, verify_snapshot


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
    spot = commands.add_parser("spot-fetch", help="Acquire the Stage 1c public spot snapshot")
    spot.add_argument("--stage0-manifest", required=True, type=Path)
    spot.add_argument("--store", required=True, type=Path)
    spot_check = commands.add_parser("spot-verify", help="Verify the Stage 1c spot snapshot offline")
    spot_check.add_argument("--manifest", required=True, type=Path)
    spot_check.add_argument("--report", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.command == "verify":
        if not verify(args.store, args.snapshot, args.report):
            parser.exit(1, f"Stage 0 FAIL: {args.report}\n")
        print(f"Stage 0 PASS: {args.report}")
        return
    if args.command == "spot-verify":
        report = verify_snapshot(args.manifest)
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(__import__('json').dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"Stage 1c spot PASS: {args.report}")
        return
    try:
        if args.command == "spot-fetch":
            import httpx
            from okx.PublicData import PublicAPI
            with PublicAPI(flag="0") as client:
                manifest = build_snapshot(store=args.store, stage0_manifest=args.stage0_manifest, client=client)
        else:
            manifest = (assemble_snapshot(store=args.store, snapshot_id=args.snapshot) if args.command == "fetch"
                        else capture_instruments(args.store, args.snapshot))
    except (httpx.HTTPError, OSError, ValueError) as exc:
        parser.exit(1, f"Instrument capture failed: {exc}\n")
    print(f"Saved snapshot manifest to {manifest}")


if __name__ == "__main__":
    main()
