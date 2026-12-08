"""Publish a complete, replayable walk-forward prediction artifact."""

import hashlib
import json
import platform
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq

from okx_lab.signal_dataset.features import feature_allowlist_for_version
from okx_lab.signal_dataset.inputs import HOUR, INSTRUMENTS

from .decisions import INFORMATIONAL_GRID, PROVISIONAL_TAU, decide
from .diagnostics import score_development
from .inputs import ModelDataset
from .model import MODEL_PARAMS, FitAudit, fit_fold
from .splits import CLASS_NAMES, make_folds

STAMP = pa.timestamp("ms", tz="UTC")
HOLDOUT_SCHEMA = pa.schema([
    ("inst_id", pa.string()),
    *((key, STAMP) for key in ("bar_open_utc", "decision_utc", "label_end_utc", "fold_start_utc")),
    *((f"p_{name}", pa.float64()) for name in CLASS_NAMES),
    ("decision", pa.string()), ("abstention_reason", pa.string()),
])
LABEL_FIELDS = ("label", "label_status", "forward_return")
DEV_SCHEMA = pa.schema([
    *HOLDOUT_SCHEMA, ("label", pa.string()), ("label_status", pa.string()), ("forward_return", pa.float64()),
])


def _predict(dataset: ModelDataset, audit: FitAudit) -> tuple[dict, dict | None]:
    if not dataset.rows:
        raise ValueError("Cannot run with an empty dataset")
    dataset_schema_version = dataset.manifest["schema_version"]
    feature_order = feature_allowlist_for_version(dataset_schema_version)
    if tuple(dataset.manifest["feature_allowlist"]) != feature_order:
        raise ValueError("Dataset feature_allowlist disagrees with schema version")
    emit_diagnostics = dataset_schema_version == 1

    end = max(row["decision_utc"] for row in dataset.rows) + HOUR
    history = {inst: [row for row in dataset.rows if row["inst_id"] == inst] for inst in INSTRUMENTS}
    output = {"development": [], "holdout": []}
    diagnostic_rows = {inst: [] for inst in INSTRUMENTS}
    for fold in make_folds(end):
        for inst, rows in history.items():
            current = [row for row in rows if fold.start <= row["decision_utc"] < fold.end]
            if not current:
                continue
            probabilities = fit_fold(
                inst, fold, rows, current, audit, feature_order=feature_order
            )
            if fold.phase == "development" and emit_diagnostics:
                counts = audit.fits[-1]["training_class_counts"]
                baseline = tuple((count + 1) / (sum(counts) + len(CLASS_NAMES)) for count in counts)
            for source, p in zip(current, probabilities, strict=True):
                available = source["range_fraction_1h"] is not None
                decision, reason = decide(p, available)
                result = {
                    **{key: source[key] for key in ("inst_id", "bar_open_utc", "decision_utc", "label_end_utc")},
                    "fold_start_utc": fold.start,
                    **dict(zip((f"p_{name}" for name in CLASS_NAMES), p, strict=True)),
                    "decision": decision, "abstention_reason": reason,
                }
                if fold.phase == "development":
                    result.update({key: source[key] for key in LABEL_FIELDS})
                    if emit_diagnostics:
                        diagnostic_rows[inst].append({
                            **result, "phase": fold.phase, "available": available,
                            "baseline": baseline, "probabilities": p,
                        })
                output[fold.phase].append(result)

    for rows in output.values():
        rows.sort(key=lambda row: (row["inst_id"], row["decision_utc"]))
    if not emit_diagnostics:
        return output, None
    report = {
        "phase": "development",
        "informational_threshold_count": len(INFORMATIONAL_GRID),
        "swaps": {inst: {"primary": score_development(rows),
                         "informational_sweep": [score_development(rows, tau) for tau in INFORMATIONAL_GRID]}
                  for inst, rows in diagnostic_rows.items()},
    }
    return output, report


def _write_json(path: Path, value: dict) -> None:
    path.write_bytes((json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n").encode())


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def publish_run(dataset: ModelDataset, output: Path, code_revision: str, strategy_spec_commit: str) -> Path:
    if output.exists():
        raise FileExistsError(f"Prediction output already exists: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    env = {name: version(name) for name in ("catboost", "numpy", "pandas", "pyarrow", "scipy")}
    env.update(python=platform.python_version(), platform=platform.platform())
    if env["catboost"] != "1.2.8":
        raise ValueError("Expected CatBoost 1.2.8")
    dataset_schema_version = dataset.manifest["schema_version"]
    feature_order = feature_allowlist_for_version(dataset_schema_version)
    manifest = {
        "schema_version": 1, "code_revision": code_revision, "strategy_evaluation_spec_commit": strategy_spec_commit,
        "dataset_manifest_sha256": dataset.manifest_sha256,
        "dataset_file_sha256": dataset.manifest["dataset_file_sha256"],
        "source_snapshot_id": dataset.manifest["source_snapshot_id"],
        "input_file_sha256": dataset.manifest["input_file_sha256"],
        "outage_list_canonical_sha256": dataset.manifest["outage_list_canonical_sha256"],
        "dataset_costs": dataset.manifest["costs"], "horizon_hours": dataset.manifest["horizon_hours"],
        "feature_order": feature_order, "class_ids": dict(enumerate(CLASS_NAMES)),
        "configured_params": dict(MODEL_PARAMS), "provisional_tau": PROVISIONAL_TAU, "environment": env,
    }
    if dataset_schema_version != 1:
        manifest["dataset_schema_version"] = dataset_schema_version
    audit = FitAudit()
    try:
        predictions, diagnostics = _predict(dataset, audit)
        with TemporaryDirectory(dir=output.parent, prefix=".predictions-") as staging:
            directory = Path(staging)
            prediction_files = {}
            for phase, schema in (("development", DEV_SCHEMA), ("holdout", HOLDOUT_SCHEMA)):
                path = directory / f"{phase}.parquet"
                table = pa.Table.from_pylist(predictions[phase], schema=schema)
                pq.write_table(table, path, compression="zstd")
                prediction_files[phase] = {
                    "path": path.name, "file_sha256": _digest(path), "row_count": table.num_rows,
                }
            if diagnostics is not None:
                diagnostics_path = directory / "development_diagnostics.json"
                _write_json(diagnostics_path, diagnostics)
                diagnostics_meta = {"path": diagnostics_path.name, "file_sha256": _digest(diagnostics_path)}
            else:
                diagnostics_meta = None
            _write_json(directory / "manifest.json", {
                **manifest, **audit.summary(), "fits": audit.fits, "prediction_files": prediction_files,
                "development_diagnostics": diagnostics_meta,
            })
            directory.rename(output)
    except (Exception, KeyboardInterrupt) as exc:
        _write_json(output.parent / f"{output.name}.failed-{uuid4().hex}.json", {
            **manifest, **audit.summary(), "fits": audit.fits, "status": "failed",
            "error": f"{type(exc).__name__}: {exc}",
        })
        raise
    return output / "manifest.json"
