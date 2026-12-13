from decimal import Decimal
from okx_lab.funding_carry.selection import select_cell, gate

def test_selection_tie_prefers_higher_threshold():
    assert select_cell([{"theta_in": Decimal(".0001"), "return": Decimal(".1")}, {"theta_in": Decimal(".0002"), "return": Decimal(".1")}])["theta_in"] == Decimal(".0002")

def test_strict_gates_and_r0_fallback():
    assert not gate(Decimal(".05"), Decimal(".09"), False)
    assert gate(Decimal(".0501"), Decimal(".099"), False)
