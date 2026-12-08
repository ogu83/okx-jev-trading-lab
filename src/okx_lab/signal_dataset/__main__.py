"""Command line entry point for the offline signal dataset build."""

import argparse
from pathlib import Path

from .dataset import APPROVED_HORIZONS, APPROVED_SCHEMA_VERSIONS, publish_dataset


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build")
    build.add_argument("--snapshot", type=Path, required=True)
    build.add_argument("--schema-version", type=int, choices=APPROVED_SCHEMA_VERSIONS, default=1)
    build.add_argument("--horizon-hours", type=int, choices=APPROVED_HORIZONS, required=True)
    build.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        manifest = publish_dataset(
            args.snapshot,
            args.horizon_hours,
            args.output,
            schema_version=args.schema_version,
        )
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Dataset build failed: {exc}\n")
    print(f"Saved dataset manifest to {manifest}")


if __name__ == "__main__":
    main()
