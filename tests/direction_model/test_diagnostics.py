import math
from datetime import timedelta

import pytest

from okx_lab.direction_model.decisions import decide
from okx_lab.direction_model.diagnostics import score_development
from okx_lab.direction_model.splits import HOLDOUT_START


@pytest.mark.parametrize(("probabilities","available","expected"), [
    ((.2,.35,.45),True,("long",None)), ((.45,.1,.45),True,("abstain","tie")),
    ((.2,.6,.2),True,("abstain","no_trade_argmax")), ((.39,.2,.41),True,("abstain","below_threshold")),
    ((.8,.1,.1),False,("abstain","unavailable_candle")),
])
def test_decisions(probabilities,available,expected):
    assert decide(probabilities, available) == expected


def test_diagnostics_known_rates_and_holdout_guard():
    rows = [
        {"phase":"development", "label":"short", "label_status":"valid", "probabilities":(.8,.1,.1), "available":True,
         "baseline":(.5,.25,.25)},
        {"phase":"development", "label":"no_trade", "label_status":"valid", "probabilities":(.1,.1,.8), "available":True,
         "baseline":(.5,.25,.25)},
        {"phase":"development", "label":None, "label_status":"window_end", "probabilities":(.1,.1,.8), "available":True,
         "baseline":(.5,.25,.25)},
    ]
    report = score_development(rows)
    assert report["log_loss"] == pytest.approx(-(math.log(.8) + math.log(.1)) / 2)
    assert report["baseline_log_loss"] == pytest.approx(-(math.log(.5) + math.log(.25)) / 2)
    assert report["hit_rate"] == .5
    assert report["scored_trades"] == 2 and report["trades_without_valid_label"] == 1
    assert score_development([])["hit_rate"] is None
    with pytest.raises(ValueError, match="development"):
        score_development([{**rows[0], "phase":"holdout"}])


@pytest.mark.parametrize(("horizon", "expected_excluded"), [(1, 0), (4, 3), (8, 7)])
def test_development_diagnostics_exclude_labels_ending_after_holdout_start(horizon, expected_excluded):
    rows = []
    for hours_before in range(10, 0, -1):
        decision_utc = HOLDOUT_START - timedelta(hours=hours_before)
        label_end_utc = decision_utc + timedelta(hours=horizon)
        crosses = label_end_utc > HOLDOUT_START
        rows.append({
            "phase": "development",
            "decision_utc": decision_utc,
            "label_end_utc": label_end_utc,
            "label": "short" if crosses else "long",
            "label_status": "valid",
            "probabilities": (0.05, 0.05, 0.90),
            "available": True,
            "baseline": (1 / 3, 1 / 3, 1 / 3),
        })
    report = score_development(rows)
    expected_eligible = 10 - expected_excluded
    assert report["rows"] == 10
    assert report["excluded_boundary_rows"] == expected_excluded
    assert report["scored_rows"] == expected_eligible
    assert report["trades"] == expected_eligible
    assert report["scored_trades"] == expected_eligible
    assert report["abstentions"] == 0
    assert report["trade_coverage"] == 1.0
    assert report["hit_rate"] == 1.0
    assert report["log_loss"] == pytest.approx(-math.log(0.90))
