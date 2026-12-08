"""Development-only CLI for Stage 1 strategy evaluation (Round 2 and Round 3; no score-holdout command)."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from okx_lab.direction_model.__main__ import DM7_STRATEGY_SPEC_COMMIT, STRATEGY_SPEC_COMMIT
from okx_lab.signal_dataset.dataset import block_network

from .selection import (
    CANDIDATE_HORIZONS,
    DATASETS_BY_ROUND,
    DEVELOPMENT_ROUND,
    PREDICTIONS_BY_ROUND,
    SUPPORTED_DEVELOPMENT_ROUNDS,
    development_fold_starts,
    evaluate_development_grid_with_trades,
    load_development_decisions_for_horizon,
    load_development_market_from_snapshot,
    verify_market_slice_facts,
    verify_price_invariant_against_datasets,
    verify_provisional_decision_reproduction,
)

SPEC_COMMIT_BY_ROUND = {
    2: STRATEGY_SPEC_COMMIT,
    3: DM7_STRATEGY_SPEC_COMMIT,
}


def _git(*args: str) -> str:
    return subprocess.check_output(["git", *args], text=True).strip()


def _progress(message: str) -> None:
    print(f"[strategy-evaluation] {message}", file=sys.stderr, flush=True)


def _add_round_input_args(subparser: argparse.ArgumentParser) -> None:
    subparser.add_argument(
        "--round",
        type=int,
        choices=SUPPORTED_DEVELOPMENT_ROUNDS,
        default=DEVELOPMENT_ROUND,
    )
    subparser.add_argument("--snapshot", type=Path, required=True)
    subparser.add_argument("--dataset-1h", type=Path, default=None)
    subparser.add_argument("--dataset-4h", type=Path, default=None)
    subparser.add_argument("--dataset-8h", type=Path, default=None)
    subparser.add_argument("--predictions-1h", type=Path, default=None)
    subparser.add_argument("--predictions-4h", type=Path, default=None)
    subparser.add_argument("--predictions-8h", type=Path, default=None)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m okx_lab.strategy_evaluation",
        description=__doc__,
    )
    commands = parser.add_subparsers(dest="command", required=True)

    preflight = commands.add_parser(
        "preflight",
        help="Verify Stage 0 snapshot slice, pinned Round 2/3 artifacts, and tau=0.45 decision reproduction offline.",
    )
    _add_round_input_args(preflight)

    dev = commands.add_parser(
        "evaluate-development",
        help="Run the 15-candidate development PnL evaluation offline (development rows only).",
    )
    _add_round_input_args(dev)
    dev.add_argument("--output", type=Path, required=True)
    return parser


def resolve_round_paths(
    args: argparse.Namespace, *, root: Path | None = None
) -> tuple[dict[int, Path], dict[int, Path], str]:
    round_num = args.round
    if type(round_num) is not int or round_num not in SUPPORTED_DEVELOPMENT_ROUNDS:
        raise ValueError(f"Supported development rounds are {SUPPORTED_DEVELOPMENT_ROUNDS}")
    base = (Path(_git("rev-parse", "--show-toplevel")) if root is None else root).resolve()
    ds_reg = DATASETS_BY_ROUND[round_num]
    pr_reg = PREDICTIONS_BY_ROUND[round_num]

    raw_ds = {1: args.dataset_1h, 4: args.dataset_4h, 8: args.dataset_8h}
    raw_pr = {1: args.predictions_1h, 4: args.predictions_4h, 8: args.predictions_8h}
    dataset_paths: dict[int, Path] = {}
    prediction_paths: dict[int, Path] = {}
    for horizon in CANDIDATE_HORIZONS:
        expected_ds = (base / ds_reg[horizon]["relative_dir"]).resolve()
        expected_pr = (base / pr_reg[horizon]["relative_dir"]).resolve()
        actual_ds = expected_ds if raw_ds[horizon] is None else raw_ds[horizon].resolve()
        actual_pr = expected_pr if raw_pr[horizon] is None else raw_pr[horizon].resolve()
        if actual_ds != expected_ds:
            raise ValueError(
                f"Round {round_num} requires approved {horizon}h dataset directory {expected_ds}"
            )
        if actual_pr != expected_pr:
            raise ValueError(
                f"Round {round_num} requires approved {horizon}h prediction directory {expected_pr}"
            )
        dataset_paths[horizon] = actual_ds
        prediction_paths[horizon] = actual_pr

    return dataset_paths, prediction_paths, SPEC_COMMIT_BY_ROUND[round_num]


def run_preflight(args: argparse.Namespace) -> dict:
    dataset_paths, prediction_paths, spec_commit = resolve_round_paths(args)
    revision = _git("rev-parse", "HEAD")
    _git("merge-base", "--is-ancestor", spec_commit, revision)
    _git("cat-file", "-e", f"{spec_commit}:SPEC-strategy-evaluation.md")

    with block_network():
        _progress(f"start preflight round={args.round}")
        market, _ = load_development_market_from_snapshot(args.snapshot)
        _progress("preflight check snapshot digests and holdout wall slice loaded")
        market_facts = verify_market_slice_facts(market)
        _progress("preflight check market slice facts passed")
        decisions_by_horizon = {}
        for horizon in CANDIDATE_HORIZONS:
            rows, _ = load_development_decisions_for_horizon(
                dataset_paths[horizon],
                prediction_paths[horizon],
                horizon_hours=horizon,
                development_round=args.round,
                verify_pinned_hashes=True,
            )
            decisions_by_horizon[horizon] = rows
            _progress(f"preflight check pinned artifacts verified round={args.round} H={horizon}")
        decision_check = verify_provisional_decision_reproduction(
            decisions_by_horizon, prediction_paths
        )
        _progress("preflight check provisional decision reproduction passed")
    return {
        "passed": True,
        "development_round": args.round,
        "decision_reproduction": decision_check,
        "market_slice_facts": market_facts,
    }


def run_evaluate_development(args: argparse.Namespace) -> Path:
    if args.output.exists():
        raise FileExistsError(f"Development evaluation output already exists: {args.output}")
    if _git("status", "--porcelain"):
        raise ValueError("Commit strategy-evaluation code and configuration before running evaluation")
    dataset_paths, prediction_paths, spec_commit = resolve_round_paths(args)
    revision = _git("rev-parse", "HEAD")
    _git("merge-base", "--is-ancestor", spec_commit, revision)
    _git("cat-file", "-e", f"{spec_commit}:SPEC-strategy-evaluation.md")

    with block_network():
        run_started = time.perf_counter()
        _progress(f"start evaluate-development round={args.round}")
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
                development_round=args.round,
                verify_pinned_hashes=True,
            )
            decisions_by_horizon[horizon] = rows
            horizon_provenance[str(horizon)] = prov
            _progress(f"preflight check pinned artifacts verified round={args.round} H={horizon}")

        decision_check = verify_provisional_decision_reproduction(
            decisions_by_horizon, prediction_paths
        )
        _progress("preflight check provisional decision reproduction passed")
        report, trades_by_horizon = evaluate_development_grid_with_trades(
            decisions_by_horizon,
            market,
            fold_starts=development_fold_starts(),
            development_round=args.round,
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
            "strategy_evaluation_spec_commit": spec_commit,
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
        if args.command == "preflight":
            info = run_preflight(args)
            print(
                f"Verified Round {info['development_round']} strategy-evaluation preflight "
                f"across {len(CANDIDATE_HORIZONS)} horizons"
            )
            return
        saved = run_evaluate_development(args)
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Strategy-evaluation command failed: {exc}\n")
    print(f"Saved development strategy evaluation to {saved}")


if __name__ == "__main__":
    main()
