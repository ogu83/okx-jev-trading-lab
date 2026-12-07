"""Verify inputs or generate the two offline prediction exports."""

import argparse
import subprocess
from pathlib import Path

from okx_lab.signal_dataset.dataset import block_network

from .inputs import APPROVED_DATASETS, load_dataset

STRATEGY_SPEC_COMMIT = "bc57ca0804dbd4d87b4f0105a864b01227e46aaa"


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], text=True).strip()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    preflight = commands.add_parser("preflight")
    preflight.add_argument("--dataset", required=True, type=Path)
    run = commands.add_parser("run")
    run.add_argument("--dataset", required=True, type=Path)
    run.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        root = Path(git("rev-parse", "--show-toplevel"))
        approved_dirs = {
            (root / entry["relative_dir"]).resolve(): horizon
            for horizon, entry in APPROVED_DATASETS.items()
        }
        resolved_dataset = args.dataset.resolve()
        if resolved_dataset not in approved_dirs:
            raise ValueError("Expected one of the approved signal dataset directories (1h, 4h, 8h)")
        if args.command == "run":
            if any(args.output.resolve().is_relative_to(directory) for directory in approved_dirs):
                raise ValueError("Prediction output must be outside the dataset")
            if git("status", "--porcelain"):
                raise ValueError("Commit the model code and configuration before the real run")
            revision = git("rev-parse", "HEAD")
            git("merge-base", "--is-ancestor", STRATEGY_SPEC_COMMIT, revision)
            git("cat-file", "-e", f"{STRATEGY_SPEC_COMMIT}:SPEC-strategy-evaluation.md")
        with block_network():
            dataset = load_dataset(args.dataset)
            if dataset.manifest["horizon_hours"] != approved_dirs[resolved_dataset]:
                raise ValueError("Dataset directory horizon mismatch")
            if args.command == "preflight":
                print(
                    f"Verified {dataset.manifest['horizon_hours']}h dataset hashes and schema "
                    f"for {len(dataset.rows)} rows"
                )
                return
            from .run import publish_run
            manifest_path = publish_run(dataset, args.output, revision, STRATEGY_SPEC_COMMIT)
        print(f"Saved prediction manifest to {manifest_path}")
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Direction-model command failed: {exc}\n")


if __name__ == "__main__":
    main()
