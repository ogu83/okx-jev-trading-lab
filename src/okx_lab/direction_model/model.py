"""Fixed single-thread CatBoost fits and fold provenance."""

from collections import Counter
from dataclasses import dataclass, field
from types import MappingProxyType

from catboost import CatBoostClassifier

from okx_lab.signal_dataset.features import FEATURE_ALLOWLIST

from .splits import CLASS_NAMES, Fold, training_rows

MODEL_PARAMS = MappingProxyType({
    "loss_function": "MultiClass", "eval_metric": "MultiClass",
    "iterations": 300, "depth": 4, "learning_rate": 0.03, "l2_leaf_reg": 10,
    "boosting_type": "Plain", "bootstrap_type": "No", "random_strength": 0,
    "random_seed": 20261206, "thread_count": 1, "task_type": "CPU",
    "nan_mode": "Min", "classes_count": 3, "use_best_model": False,
    "allow_writing_files": False, "verbose": False,
})


@dataclass
class FitAudit:
    fits: list[dict] = field(default_factory=list)

    def summary(self) -> dict[str, int]:
        return {
            "configurations_attempted": int(bool(self.fits)),
            "fits_attempted": len(self.fits),
            "fits_completed": sum(item["status"] == "complete" for item in self.fits),
            "fits_failed": sum(item["status"] == "failed" for item in self.fits),
        }


def matrix(
    rows: list[dict], *, feature_order: tuple[str, ...] = FEATURE_ALLOWLIST
) -> list[list[float]]:
    return [[row[name] if row[name] is not None else float("nan") for name in feature_order]
            for row in rows]


def fit_fold(
    inst: str,
    fold: Fold,
    history: list[dict],
    prediction_rows: list[dict],
    audit: FitAudit,
    *,
    feature_order: tuple[str, ...] = FEATURE_ALLOWLIST,
) -> list[tuple[float, ...]]:
    train, purged = training_rows(history, fold.start)
    train.sort(key=lambda row: row["decision_utc"])
    counts = Counter(row["label"] for row in train)
    latest = max((row["label_end_utc"] for row in train), default=None)
    detail = {
        "inst_id": inst, "phase": fold.phase, "fold_start": fold.start.isoformat(),
        "fold_end": fold.end.isoformat(), "purged_rows": purged,
        "training_label_end_max": latest.isoformat() if latest is not None else None,
        "training_rows": len(train), "prediction_rows": len(prediction_rows),
        # Holdout fits use expanding labels. Avoid publishing their class counts.
        "status": "started",
    }
    if fold.phase == "development":
        detail["training_class_counts"] = [counts[name] for name in CLASS_NAMES]
    audit.fits.append(detail)
    try:
        if set(counts) != set(CLASS_NAMES):
            raise ValueError(f"{inst} {fold.start.isoformat()}: training requires all three classes")
        model = CatBoostClassifier(**MODEL_PARAMS)
        model.fit(
            matrix(train, feature_order=feature_order),
            [CLASS_NAMES.index(row["label"]) for row in train],
        )
        detail["resolved_params"] = model.get_all_params()
        detail["status"] = "complete"
        indices = [list(model.classes_).index(class_id) for class_id in range(len(CLASS_NAMES))]
        return [
            tuple(float(row[idx]) for idx in indices)
            for row in model.predict_proba(
                matrix(prediction_rows, feature_order=feature_order), thread_count=1
            )
        ]
    except Exception as exc:
        if detail["status"] != "complete":
            detail.update(status="failed", error=f"{type(exc).__name__}: {exc}")
        raise
