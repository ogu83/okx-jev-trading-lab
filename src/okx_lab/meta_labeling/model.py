"""Frozen binary CatBoost fits and development-only Stage 1b predictions."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from fractions import Fraction
from types import MappingProxyType

from catboost import CatBoostClassifier, __version__ as CATBOOST_VERSION

from okx_lab.direction_model.model import MODEL_PARAMS as DIRECTION_PARAMS, FitAudit, matrix
from okx_lab.direction_model.splits import DEV_START, GAP, HOLDOUT_START, TRAIN_START, Fold, make_folds
from okx_lab.market_data.instruments import INSTRUMENTS
from okx_lab.signal_dataset.inputs import Hour, Inputs

from .barriers import BARRIERS, Barrier, BarrierLabel, resolve_label
from .inputs import FEATURE_ORDER, build_development_features
from .primary import RETURN_FEATURES, Side, primary_side

DELTAS = (Decimal("0.00"), Decimal("0.05"), Decimal("0.10"))
MODEL_PARAMS = MappingProxyType({
    **{key: value for key, value in DIRECTION_PARAMS.items() if key != "classes_count"},
    "loss_function": "Logloss",
    "eval_metric": "Logloss",
})
FeatureRow = dict[str, float | int | None]


@dataclass(frozen=True)
class Opportunity:
    entry: Hour
    side: Side
    features: FeatureRow


@dataclass(frozen=True)
class TrainingRow:
    opportunity: Opportunity
    exit: BarrierLabel


@dataclass(frozen=True)
class Prediction:
    opportunity: Opportunity
    fold_start_utc: datetime
    probability: float
    base_rate: Fraction


@dataclass(frozen=True)
class PredictionRun:
    predictions: dict[tuple[str, str], dict[str, tuple[Prediction, ...]]]
    manifest: dict


def take_trade(probability: float, base_rate: Fraction, delta: Decimal) -> bool:
    cutoff = base_rate + Fraction(delta)
    return cutoff <= 1 and Fraction(probability) >= cutoff


def build_opportunities(
    hours: Sequence[Hour],
    features: Mapping[datetime, FeatureRow],
    rule: str,
    barrier: Barrier,
    *,
    phase_end_utc: datetime,
) -> list[Opportunity]:
    result = []
    for hour in hours:
        if not hour.available or hour.decision_utc + barrier.max_hold > phase_end_utc:
            continue
        row = features[hour.decision_utc]
        volatility = row["realized_volatility_24h"]
        if volatility is None or not 0 < volatility < 0.5:
            continue
        side = primary_side(rule, row)
        if side is not None:
            result.append(Opportunity(hour, side, row))
    return result


def label_opportunities(
    opportunities: Sequence[Opportunity],
    hours: Sequence[Hour],
    barrier: Barrier,
    *,
    phase_end_utc: datetime,
) -> list[TrainingRow]:
    by_open = {hour.bar_open_utc: hour for hour in hours}
    result = []
    for opportunity in opportunities:
        outcome = resolve_label(
            entry=opportunity.entry,
            side=opportunity.side,
            volatility=opportunity.features["realized_volatility_24h"],
            barrier=barrier,
            hours=by_open,
            phase_end_utc=phase_end_utc,
        )
        if outcome is not None:
            result.append(TrainingRow(opportunity, outcome))
    return result


def fit_fold(
    rule: str,
    barrier: str,
    inst: str,
    fold: Fold,
    history: Sequence[TrainingRow],
    opportunities: Sequence[Opportunity],
    audit: FitAudit,
) -> tuple[Prediction, ...]:
    if fold.phase != "development" or not DEV_START <= fold.start < fold.end <= HOLDOUT_START:
        raise ValueError("Fit exceeds the development wall")
    if any(not fold.start <= row.entry.decision_utc < fold.end for row in opportunities):
        raise ValueError("Prediction decisions must lie within the development fold")
    pool = [row for row in history if TRAIN_START <= row.opportunity.entry.decision_utc < fold.start]
    train = sorted((row for row in pool if row.exit.label_end_utc < fold.start - GAP),
                   key=lambda row: row.opportunity.entry.decision_utc)
    labels = [row.exit.label for row in train]
    n_tp = sum(labels)
    base_rate = Fraction(n_tp, len(train)) if train else None
    latest = max((row.exit.label_end_utc for row in train), default=None)
    detail = {
        "rule": rule, "barrier": barrier, "inst_id": inst, "phase": fold.phase,
        "fold_start": fold.start.isoformat(), "fold_end": fold.end.isoformat(),
        "n_train": len(train), "n_tp": n_tp,
        "b": None if base_rate is None else {"numerator": base_rate.numerator, "denominator": base_rate.denominator},
        "purged_rows": len(pool) - len(train), "prediction_rows": len(opportunities),
        "training_label_end_max": latest.isoformat() if latest is not None else None, "status": "started",
    }
    audit.fits.append(detail)
    try:
        if set(labels) != {0, 1}:
            raise ValueError(f"{inst} {fold.start.isoformat()}: training requires both binary classes")
        classifier = CatBoostClassifier(**MODEL_PARAMS)
        classifier.fit(matrix([row.opportunity.features for row in train], feature_order=FEATURE_ORDER), labels)
        classes = list(classifier.classes_)
        if len(classes) != 2 or set(classes) != {0, 1}:
            raise ValueError("Expected fitted binary class IDs 0 and 1")
        tp_column = classes.index(1)
        predictions = ()
        if opportunities:
            probabilities = classifier.predict_proba(
                matrix([row.features for row in opportunities], feature_order=FEATURE_ORDER), thread_count=1,
            )
            predictions = tuple(
                Prediction(row, fold.start, float(scores[tp_column]), base_rate)
                for row, scores in zip(opportunities, probabilities, strict=True)
            )
        detail.update(status="complete", resolved_params=classifier.get_all_params())
        return predictions
    except Exception as exc:
        detail.update(status="failed", error=f"{type(exc).__name__}: {exc}")
        raise


def run_development_predictions(
    inputs: Inputs,
    *,
    code_revision: str,
    spec_revision: str,
    phase_end_utc: datetime = HOLDOUT_START,
    audit: FitAudit | None = None,
) -> PredictionRun:
    if not DEV_START < phase_end_utc <= HOLDOUT_START:
        raise ValueError("Prediction run exceeds the development wall")
    if audit is None:
        audit = FitAudit()
    features = build_development_features(inputs)
    scoped = replace(inputs, hours={
        inst: tuple(hour for hour in inputs.hours[inst] if hour.decision_utc <= phase_end_utc)
        for inst in INSTRUMENTS
    })
    folds = make_folds(phase_end_utc)
    predictions = {}
    for rule in RETURN_FEATURES:
        for barrier_id, barrier in BARRIERS.items():
            by_inst = {}
            for inst, hours in scoped.hours.items():
                opportunities = build_opportunities(hours, features[inst], rule, barrier, phase_end_utc=phase_end_utc)
                labeled = label_opportunities(opportunities, hours, barrier, phase_end_utc=phase_end_utc)
                by_inst[inst] = tuple(
                    prediction
                    for fold in folds
                    for prediction in fit_fold(
                        rule, barrier_id, inst, fold, labeled,
                        [row for row in opportunities if fold.start <= row.entry.decision_utc < fold.end],
                        audit,
                    )
                )
            predictions[(rule, barrier_id)] = by_inst
    manifest = {
        "phase": "development", "phase_start_utc": DEV_START.isoformat(), "phase_end_utc": phase_end_utc.isoformat(),
        "code_revision": code_revision, "spec_revision": spec_revision, "catboost_version": CATBOOST_VERSION,
        "input_file_sha256": dict(inputs.input_file_sha256),
        "outage_list_canonical_sha256": inputs.outage_list_canonical_sha256,
        "feature_order": list(FEATURE_ORDER), "configured_params": dict(MODEL_PARAMS),
        "fits": list(audit.fits), **audit.summary(),
        "configurations_attempted": len(predictions),
    }
    return PredictionRun(predictions, manifest)
