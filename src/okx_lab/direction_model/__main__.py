"""Verify inputs or generate the two offline prediction exports."""

import argparse
import subprocess
from pathlib import Path

from .inputs import load_dataset

STRATEGY_SPEC_COMMIT = "3f9f58a4ea2264665dacf21dbfd5e5779d691820"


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
        if args.dataset.resolve() != (root / "runs/stage-1/signal-dataset").resolve():
            raise ValueError("Expected the approved signal dataset directory")
        if args.command == "run":
            if args.output.resolve().is_relative_to(args.dataset.resolve()):
                raise ValueError("Prediction output must be outside the dataset")
            if git("status", "--porcelain"):
                raise ValueError("Commit the model code and configuration before the real run")
            revision = git("rev-parse", "HEAD")
            git("merge-base", "--is-ancestor", STRATEGY_SPEC_COMMIT, revision)
            git("cat-file", "-e", f"{STRATEGY_SPEC_COMMIT}:SPEC-strategy-evaluation.md")
        dataset = load_dataset(args.dataset)
        if args.command == "preflight":
            print(f"Verified dataset hashes and schema for {len(dataset.rows)} rows")
            return
        from .run import publish_run
        print(f"Saved prediction manifest to {publish_run(dataset, args.output, revision, STRATEGY_SPEC_COMMIT)}")
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Direction-model command failed: {exc}\n")


if __name__ == "__main__":
    main()
