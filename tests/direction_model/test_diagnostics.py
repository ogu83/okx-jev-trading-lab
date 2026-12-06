import math

import pytest

from okx_lab.direction_model.decisions import decide
from okx_lab.direction_model.diagnostics import score_development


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
