"""Calendar folds with expanding history and a strict label-end cutoff."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

TRAIN_START = datetime(2022, 3, 1, tzinfo=UTC)
DEV_START = datetime(2024, 3, 1, tzinfo=UTC)
HOLDOUT_START = datetime(2025, 9, 1, tzinfo=UTC)
END = datetime(2027, 1, 1, tzinfo=UTC)
GAP = timedelta(hours=24)
CLASS_NAMES = ("short", "no_trade", "long")


@dataclass(frozen=True)
class Fold:
    phase: str
    start: datetime
    end: datetime


def make_folds(dataset_end: datetime) -> list[Fold]:
    end = min(dataset_end, END)
    start = DEV_START
    folds = []
    while start < end:
        following = start.replace(year=start.year + start.month // 12, month=start.month % 12 + 1)
        folds.append(Fold("development" if start < HOLDOUT_START else "holdout", start, min(following, end)))
        start = following
    return folds


def training_rows(rows: list[dict], start: datetime) -> tuple[list[dict], int]:
    pool = [row for row in rows if TRAIN_START <= row["decision_utc"] < start
            and row["label_status"] == "valid" and row["label"] in CLASS_NAMES]
    eligible = [row for row in pool if row["label_end_utc"] < start - GAP]
    return eligible, len(pool) - len(eligible)
