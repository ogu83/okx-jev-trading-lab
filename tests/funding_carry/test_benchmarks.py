from decimal import Decimal
from okx_lab.funding_carry.benchmarks import compose, random_timing, random_passes, annualized_return, max_drawdown, random_baseline

def test_case_7_random_composition_exact_and_deterministic():
    a=compose(300,220,3,202612130000); assert a==compose(300,220,3,202612130000)
    assert sum(d for _,d in a)==220 and all(d>=72 for _,d in a)
    assert random_timing(300,3,220,202612130000)==random_timing(300,3,220,202612130000)
    assert random_passes(Decimal("1"),[Decimal("0")]*951)
    assert not random_passes(Decimal("1"),[Decimal("0")]*950+[Decimal("2")])
    assert compose(100,100,2,1) is None

def test_case_8_annualization_drawdown():
    assert annualized_return(Decimal(".01"),Decimal("2"),8760)==Decimal(".005")
    assert max_drawdown([Decimal("0"),Decimal("1"),Decimal(".5")],Decimal("2"))==Decimal(".25")

def test_case_7_random_baseline_simulates_and_is_deterministic():
    from okx_lab.funding_carry.engine import Row
    from datetime import datetime,timedelta,timezone
    rs=[Row(datetime(2025,1,1,tzinfo=timezone.utc)+timedelta(hours=i),Decimal('100'),Decimal('100'),Decimal('100')) for i in range(240)]
    a=random_baseline(rs,[],2,160,[202612130000,202612130001]); assert a==random_baseline(rs,[],2,160,[202612130000,202612130001])
