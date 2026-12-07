from datetime import UTC, datetime, timedelta

from okx_lab.direction_model.splits import make_folds, training_rows


def at(y, m, d=1):
    return datetime(y, m, d, tzinfo=UTC)


def test_calendar_folds_and_strict_label_end_purge():
    folds = make_folds(at(2026, 12, 6))
    assert len(folds) == 34
    assert folds[0].start == at(2024, 3)
    assert folds[17].end == folds[18].start == at(2025, 9)
    assert folds[18].phase == "holdout"
    assert folds[-1].end == at(2026, 12, 6)
    start = folds[0].start
    rows = [{"decision_utc": start - timedelta(hours=h),
             "label_end_utc": start - timedelta(hours=h-1),
             "label_status": "valid", "label": "long"} for h in (30,25,24)]
    assert training_rows(rows, start) == (rows[:1], 2)
    assert training_rows(rows, folds[1].start) == (rows, 0)


def test_purge_counts_and_strict_equality_across_1h_4h_8h():
    start = at(2024, 3)
    for horizon, expected_purged in ((1, 25), (4, 28), (8, 32)):
        rows = [
            {
                "decision_utc": start - timedelta(hours=hours_back),
                "label_end_utc": start - timedelta(hours=hours_back - horizon),
                "label_status": "valid",
                "label": "long",
            }
            for hours_back in range(72, 0, -1)
        ]
        eligible, purged = training_rows(rows, start)
        assert purged == expected_purged
        assert len(eligible) == 72 - expected_purged
        assert eligible[-1]["label_end_utc"] == start - timedelta(hours=25)
        assert eligible[-1]["decision_utc"] == start - timedelta(hours=25 + horizon)
        first_purged = rows[len(eligible)]
        assert first_purged["label_end_utc"] == start - timedelta(hours=24)
