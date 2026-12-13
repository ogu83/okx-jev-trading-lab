from decimal import Decimal
from okx_lab.funding_carry.selection import select_cell, decide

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
