"""Verify inputs or generate the two offline prediction exports."""

import argparse
import subprocess
from pathlib import Path

from okx_lab.signal_dataset.dataset import block_network

from .inputs import APPROVED_DATASETS_BY_SCHEMA, load_dataset

STRATEGY_SPEC_COMMIT = "bc57ca0804dbd4d87b4f0105a864b01227e46aaa"
DM7_STRATEGY_SPEC_COMMIT = "a7a36cf2be467ec031514c0340516ac372d56eec"
SPEC_COMMIT_BY_SCHEMA = {
    1: STRATEGY_SPEC_COMMIT,
    2: DM7_STRATEGY_SPEC_COMMIT,
}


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
            (root / entry["relative_dir"]).resolve(): (schema_ver, horizon)
            for schema_ver, reg in APPROVED_DATASETS_BY_SCHEMA.items()
            for horizon, entry in reg.items()
        }
        resolved_dataset = args.dataset.resolve()
        if resolved_dataset not in approved_dirs:
            raise ValueError("Expected one of the approved signal dataset directories (v1 or v2, 1h/4h/8h)")
        expected_schema_version, expected_horizon = approved_dirs[resolved_dataset]
        spec_commit = SPEC_COMMIT_BY_SCHEMA[expected_schema_version]
        if args.command == "run":
            if any(args.output.resolve().is_relative_to(directory) for directory in approved_dirs):
                raise ValueError("Prediction output must be outside the dataset")
            if git("status", "--porcelain"):
                raise ValueError("Commit the model code and configuration before the real run")
            revision = git("rev-parse", "HEAD")
            git("merge-base", "--is-ancestor", spec_commit, revision)
            git("cat-file", "-e", f"{spec_commit}:SPEC-strategy-evaluation.md")
        with block_network():
            dataset = load_dataset(args.dataset)
            if (
                dataset.manifest["schema_version"] != expected_schema_version
                or dataset.manifest["horizon_hours"] != expected_horizon
            ):
                raise ValueError("Dataset directory schema version or horizon mismatch")
            if args.command == "preflight":
                print(
                    f"Verified v{dataset.manifest['schema_version']} {dataset.manifest['horizon_hours']}h "
                    f"dataset hashes and schema for {len(dataset.rows)} rows"
                )
                return
            from .run import publish_run
            manifest_path = publish_run(dataset, args.output, revision, spec_commit)
        print(f"Saved prediction manifest to {manifest_path}")
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Direction-model command failed: {exc}\n")


if __name__ == "__main__":
    main()
