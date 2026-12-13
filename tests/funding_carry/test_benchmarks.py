from decimal import Decimal
from okx_lab.funding_carry.benchmarks import compose, random_timing, random_passes, annualized_return, max_drawdown

def test_case_7_random_composition_exact_and_deterministic():
    a=compose(240,100,3,202612130000); assert a==compose(240,100,3,202612130000)
    assert sum(d for _,d in a)==100 and all(d>=72 for _,d in a)
    assert random_timing(240,3,100,202612130000)==random_timing(240,3,100,202612130000)
    assert random_passes(Decimal("1"),[Decimal("0")]*951)
    assert not random_passes(Decimal("1"),[Decimal("0")]*950+[Decimal("2")])
    assert compose(100,100,2,1) is None

def test_case_8_annualization_drawdown():
    assert annualized_return(Decimal(".01"),Decimal("2"),8760)==Decimal(".005")
    assert max_drawdown([Decimal("0"),Decimal("1"),Decimal(".5")],Decimal("2"))==Decimal(".25")
