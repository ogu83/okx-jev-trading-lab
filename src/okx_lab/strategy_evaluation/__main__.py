"""Development-only CLI for DM6 strategy evaluation (no score-holdout command in this round)."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from okx_lab.direction_model.__main__ import STRATEGY_SPEC_COMMIT
from okx_lab.signal_dataset.dataset import block_network

from .selection import (
    CANDIDATE_HORIZONS,
    development_fold_starts,
    evaluate_development_grid_with_trades,
    load_development_decisions_for_horizon,
    load_development_market_from_snapshot,
    verify_market_slice_facts,
    verify_price_invariant_against_datasets,
    verify_provisional_decision_reproduction,
)


def _git(*args: str) -> str:
    return subprocess.check_output(["git", *args], text=True).strip()


def _progress(message: str) -> None:
    print(f"[strategy-evaluation] {message}", file=sys.stderr, flush=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m okx_lab.strategy_evaluation",
        description=__doc__,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    dev = commands.add_parser(
        "evaluate-development",
        help="Run the DM6 15-candidate development PnL evaluation offline (development rows only).",
    )
    dev.add_argument("--snapshot", type=Path, required=True)
    dev.add_argument("--dataset-1h", type=Path, default=Path("runs/stage-1/signal-dataset"))
    dev.add_argument("--dataset-4h", type=Path, default=Path("runs/stage-1/signal-dataset-4h"))
    dev.add_argument("--dataset-8h", type=Path, default=Path("runs/stage-1/signal-dataset-8h"))
    dev.add_argument("--predictions-1h", type=Path, default=Path("runs/stage-1/direction-model"))
    dev.add_argument("--predictions-4h", type=Path, default=Path("runs/stage-1/direction-model-4h"))
    dev.add_argument("--predictions-8h", type=Path, default=Path("runs/stage-1/direction-model-8h"))
    dev.add_argument("--output", type=Path, required=True)
    return parser


def run_evaluate_development(args: argparse.Namespace) -> Path:
    if args.output.exists():
        raise FileExistsError(f"Development evaluation output already exists: {args.output}")
    if _git("status", "--porcelain"):
        raise ValueError("Commit strategy-evaluation code and configuration before running evaluation")
    revision = _git("rev-parse", "HEAD")
    _git("merge-base", "--is-ancestor", STRATEGY_SPEC_COMMIT, revision)
    _git("cat-file", "-e", f"{STRATEGY_SPEC_COMMIT}:SPEC-strategy-evaluation.md")

    dataset_paths = {1: args.dataset_1h, 4: args.dataset_4h, 8: args.dataset_8h}
    prediction_paths = {1: args.predictions_1h, 4: args.predictions_4h, 8: args.predictions_8h}

    with block_network():
        run_started = time.perf_counter()
        _progress("start evaluate-development")
        market, snapshot_digests = load_development_market_from_snapshot(args.snapshot)
        _progress("preflight check snapshot digests and holdout wall slice loaded")
        market_facts = verify_market_slice_facts(market)
        _progress("preflight check market slice facts passed")
        decisions_by_horizon = {}
        horizon_provenance = {}
        for horizon in CANDIDATE_HORIZONS:
            rows, prov = load_development_decisions_for_horizon(
                dataset_paths[horizon],
                prediction_paths[horizon],
                horizon_hours=horizon,
                verify_pinned_hashes=True,
            )
            decisions_by_horizon[horizon] = rows
            horizon_provenance[str(horizon)] = prov
            _progress(f"preflight check pinned artifacts verified H={horizon}")

        decision_check = verify_provisional_decision_reproduction(
            decisions_by_horizon, prediction_paths
        )
        _progress("preflight check provisional decision reproduction passed")
        report, trades_by_horizon = evaluate_development_grid_with_trades(
            decisions_by_horizon,
            market,
            fold_starts=development_fold_starts(),
            progress=_progress,
        )
        price_check = verify_price_invariant_against_datasets(
            trades_by_horizon, dataset_paths
        )
        _progress("preflight check price invariant passed")
        preflight = {
            "passed": True,
            "decision_reproduction": decision_check,
            "price_invariant": price_check,
            "market_slice_facts": market_facts,
        }
        full_payload = {
            "schema_version": 1,
            "code_revision": revision,
            "strategy_evaluation_spec_commit": STRATEGY_SPEC_COMMIT,
            "stage0_snapshot_digests": snapshot_digests,
            "horizon_artifacts": horizon_provenance,
            "preflight": preflight,
            **report,
        }
        _progress(f"grid complete total_elapsed_s={time.perf_counter() - run_started:.1f}")
        payload_bytes = (
            json.dumps(full_payload, indent=2, sort_keys=True, allow_nan=False) + "\n"
        ).encode()
        args.output.parent.mkdir(parents=True, exist_ok=True)
        if args.output.suffix.lower() == ".json":
            with TemporaryDirectory(dir=args.output.parent, prefix=".strategy-eval-") as staging:
                tmp_file = Path(staging) / args.output.name
                tmp_file.write_bytes(payload_bytes)
                tmp_file.replace(args.output)
            return args.output
        with TemporaryDirectory(dir=args.output.parent, prefix=".strategy-eval-") as staging:
            staging_dir = Path(staging)
            (staging_dir / "development_evaluation.json").write_bytes(payload_bytes)
            staging_dir.rename(args.output)
    return args.output / "development_evaluation.json"


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        saved = run_evaluate_development(args)
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Strategy-evaluation command failed: {exc}\n")
    print(f"Saved development strategy evaluation to {saved}")


if __name__ == "__main__":
    main()
