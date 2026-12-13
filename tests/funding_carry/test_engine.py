from datetime import datetime, timedelta, timezone
from decimal import Decimal
import pytest
from okx_lab.funding_carry.engine import Row, Funding, simulate_trip, run_rule, development_guard

U=timezone.utc
def ts(i): return datetime(2025,1,1,tzinfo=U)+timedelta(hours=i)
def rows(spots, perps, highs=None, masks=None):
    highs=highs or perps; masks=masks or set()
    return [Row(ts(i),Decimal(str(s)),Decimal(str(p)),Decimal(str(h)),i in masks) for i,(s,p,h) in enumerate(zip(spots,perps,highs))]

def test_case_1_basis_exact():
    r=simulate_trip(rows([100,110],[100,112]),[],0,1)
    assert r.basis == Decimal("-.02")

def test_case_2_funding_segments_reset_and_mask_lookup():
    rs=rows([100,150,150,150],[100,150,150,150],masks={2})
    fs=[Funding(ts(1),Decimal(".0001")),Funding(ts(2),Decimal(".0002")),Funding(ts(3),Decimal(".0003"))]
    r=simulate_trip(rs,fs,0,3)
    assert r.funding == Decimal(".00065")
    assert r.resets == 1

def test_case_3_liquidation_margin_loss_at_both_leverages():
    rs=rows([100,110],[100,100],[100,199])
    assert simulate_trip(rs,[],0,1).liquidated and simulate_trip(rs,[],0,1).pnl == Decimal('-.90392')
    assert simulate_trip(rs,[],0,1,leverage=3).liquidated and simulate_trip(rs,[],0,1,leverage=3).pnl == Decimal('-0.2372533333333333333333333333')

def test_case_4_r1_strict_timing_mean_hold_and_force_close():
    fs=[Funding(ts(i),Decimal(".0002")) for i in range(21)]
    rs=rows([100]*100,[100]*100)
    out=run_rule(rs,fs,theta_in=Decimal(".0001"),phase_end=99)
    assert out.trips and out.trips[0].entry_index >= 21 and out.trips[-1].exit_index == 99

def test_case_5_r0_mask_entry_and_two_resets():
    rs=rows([100,100,150,150,225],[100,100,150,150,225],masks={0})
    out=run_rule(rs,[],rule="R0",phase_end=4)
    assert out.trips[0].entry_index==1 and out.trips[0].resets==2

def test_case_6_mtm_drawdown_carries_mask():
    rs=rows([100,90,90,100],[100,90,90,100],masks={2})
    out=run_rule(rs,[],rule="R0",phase_end=3)
    assert out.max_drawdown == Decimal('.0019')

def test_case_9_development_wall():
    with pytest.raises(ValueError): development_guard(datetime(2025,9,1,tzinfo=U))
