from decimal import Decimal
from okx_lab.funding_carry.selection import select_cell, decide
from okx_lab.funding_carry.__main__ import main
from okx_lab.funding_carry.selection import evaluate_development
import pytest

def test_case_8_selection_tie_break_and_r1_wins():
    cells=[{"theta_in":Decimal(".0001"),"return":Decimal(".1")},{"theta_in":Decimal(".0002"),"return":Decimal(".1")}]
    assert select_cell(cells)["theta_in"]==Decimal(".0002")
    r0={"return":Decimal(".06"),"drawdown":Decimal(".05"),"liquidated":False}
    r1={"return":Decimal(".08"),"drawdown":Decimal(".05"),"liquidated":False,"random_pass":True}
    assert decide(r1,r0)=="ELIGIBLE"

def test_case_8_r0_fallback_both_fail_and_zero_drawdown():
    r0={"return":Decimal(".06"),"drawdown":Decimal("0"),"liquidated":False}
    r1={"return":Decimal(".04"),"drawdown":Decimal(".2"),"liquidated":False,"random_pass":False}
    assert decide(r1,r0)=="ELIGIBLE"
    assert decide({"return":Decimal(".04"),"drawdown":Decimal(".2"),"liquidated":False,"random_pass":False},r1)=="Stage 1c FAIL"

def test_case_9_cli_refuses_missing_and_wrong_hash(tmp_path):
    spot=tmp_path/'spot.json'; perp=tmp_path/'perp.json'; spot.write_text('{}'); perp.write_text('{}')
    with pytest.raises(SystemExit): main(['preflight','--spot-manifest',str(spot),'--perpetual-manifest',str(perp)])
    with pytest.raises(SystemExit): main(['evaluate-development','--spot-manifest',str(spot),'--perpetual-manifest',str(perp)])

def test_case_5_two_pair_verdict_names_failing_pair():
    from okx_lab.funding_carry.engine import Row
    from datetime import datetime,timezone
    rs=[Row(datetime(2025,1,1,tzinfo=timezone.utc),Decimal('100'),Decimal('100'),Decimal('100'))]
    report=evaluate_development({'BTC':(rs,[]),'ETH':(rs,[])})
    assert report['verdict']=='Stage 1c FAIL' and any(x.startswith('BTC:') for x in report['failing_gates'])
