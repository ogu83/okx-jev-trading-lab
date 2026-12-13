from datetime import datetime, timezone
from decimal import Decimal
from okx_lab.funding_carry.benchmarks import annualized_return, max_drawdown, random_timing, random_passes

def test_annualization_and_drawdown():
    assert annualized_return(Decimal(".01"), Decimal("2"), 8760) == Decimal(".005")
    assert max_drawdown([Decimal("0"), Decimal("1"), Decimal(".5")], Decimal("2")) == Decimal(".25")

def test_random_timing_is_deterministic_and_strict():
    a = random_timing(10, 4, 202612130000)
    b = random_timing(10, 4, 202612130000)
    assert a == b
    assert random_passes(Decimal("1"), [Decimal("0")] * 951) == True

