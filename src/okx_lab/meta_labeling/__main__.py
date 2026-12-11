"""Offline Stage 1b development commands."""

import argparse
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from okx_lab.signal_dataset.dataset import block_network

from .evaluation import evaluate_grid
from .inputs import load_development_inputs
from .model import FitAudit, run_development_predictions

SPEC_REVISION = "0140b7811deead26d43b92e2b54b71d61558e35a"
REPORT_NAME = "development_evaluation.json"


def _git(*args: str) -> str:
    return subprocess.check_output(["git", *args], text=True).strip()


def _repo_root() -> Path:
    return Path(_git("rev-parse", "--show-toplevel")).resolve()


def _verify_revisions() -> str:
    if _git("status", "--porcelain"):
        raise ValueError("Commit Stage 1b code and configuration first")
    revision = _git("rev-parse", "HEAD")
    _git("merge-base", "--is-ancestor", SPEC_REVISION, revision)
    spec = "SPEC-meta-labeling.md"
    if _git("rev-parse", f"{revision}:{spec}") != _git("rev-parse", f"{SPEC_REVISION}:{spec}"):
        raise ValueError("Stage 1b specification differs from the approved revision")
    return revision


def _serialize(payload: dict) -> bytes:
    return (json.dumps(payload, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("ascii")


def _claim(directory: Path, slot: str, revision: str, snapshot_digest: str) -> Path:
    """Reserve one development attempt. Interrupted attempts retain their reservation."""
    directory.mkdir(parents=True, exist_ok=True)
    claim = directory / f"round-1-{slot}.json"
    try:
        with claim.open("xb") as stream:
            stream.write(_serialize({
                "development_round": 1, "slot": slot, "code_revision": revision,
                "spec_revision": SPEC_REVISION, "snapshot_manifest_sha256": snapshot_digest,
            }))
    except FileExistsError as exc:
        raise ValueError(f"Development round 1 {slot} already claimed") from exc
    return claim


def run_development(snapshot: Path, output: Path, *, revision: str, root: Path) -> Path:
    base = root / "runs" / "stage-1b"
    primary = base / "round-1"
    replay = base / "round-1-replay"
    output = output.resolve()
    if output not in (primary, replay):
        raise ValueError("Use the registered Round 1 primary or replay output directory")
    slot = "primary" if output == primary else "replay"
    if slot == "replay" and not (primary / REPORT_NAME).is_file():
        raise ValueError("Offline replay requires the completed primary report")
    if output.exists():
        raise ValueError(f"Development round 1 {slot} already has an output")
    inputs = load_development_inputs(snapshot)
    claim = _claim(base / ".development-round-claims", slot, revision, inputs.input_file_sha256["manifest.json"])
    audit = FitAudit()
    try:
        run = run_development_predictions(inputs, code_revision=revision, spec_revision=SPEC_REVISION, audit=audit)
        payload = _serialize({"schema_version": 1, "development_round": 1, **evaluate_grid(run, inputs)})
        if slot == "replay" and payload != (primary / REPORT_NAME).read_bytes():
            raise ValueError("Offline replay differs from the primary development report")
        with TemporaryDirectory(dir=base, prefix=".stage-1b-") as staging:
            staging_path = Path(staging)
            (staging_path / REPORT_NAME).write_bytes(payload)
            staging_path.rename(output)
    except Exception:
        if audit.fits:
            claim.with_suffix(".failed-fits.json").write_bytes(_serialize({"fits": audit.fits}))
        raise
    return output / REPORT_NAME


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m okx_lab.meta_labeling", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    preflight = commands.add_parser("preflight")
    evaluate = commands.add_parser("evaluate-development")
    for command in (preflight, evaluate):
        command.add_argument("--snapshot", required=True, type=Path)
        command.add_argument("--round", required=True, type=int)
    evaluate.add_argument("--output", required=True, type=Path)
    holdout = commands.add_parser("score-holdout", help="Reserved for the separately authorized ML6 slice")
    for name in ("snapshot", "approval", "output"):
        holdout.add_argument(f"--{name}", required=True, type=Path)
    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "score-holdout":
            raise ValueError("Holdout scoring is gated on ML6 and separate authorization")
        if args.round == 2:
            raise ValueError("Round 2 requires a reviewed amendment and authorization")
        if args.round != 1:
            raise ValueError("Only the registered development round 1 is available")
        revision = _verify_revisions()
        with block_network():
            if args.command == "preflight":
                inputs = load_development_inputs(args.snapshot)
                print(f"Verified Round 1 development inputs: {inputs.input_file_sha256['manifest.json']}")
                return
            output = run_development(args.snapshot, args.output, revision=revision, root=_repo_root())
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Stage 1b command failed: {exc}\n")
    print(f"Saved Stage 1b development evaluation to {output}")


if __name__ == "__main__":
    main()
