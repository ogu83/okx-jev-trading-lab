from datetime import datetime,timedelta,timezone
from decimal import Decimal
import json, pytest
from okx_lab.funding_carry.engine import Row, Funding, run_rule
from okx_lab.funding_carry import benchmarks as bm
from okx_lab.funding_carry import selection as sel

U=timezone.utc
def ts(i): return datetime(2025,1,1,tzinfo=U)+timedelta(hours=i)
def flat(n=301,mask=set()): return [Row(ts(i),Decimal('100'),Decimal('100'),Decimal('100'),i in mask) for i in range(n)]

def test_F1_mtm_exact_across_reset():
    rs=[Row(ts(0),Decimal(100),Decimal(100),Decimal(100)),Row(ts(1),Decimal(150),Decimal(150),Decimal(150)),Row(ts(2),Decimal(150),Decimal(153),Decimal(153)),Row(ts(3),Decimal(150),Decimal(150),Decimal(150))]
    x=run_rule(rs,[],rule='R0',phase_end=3)
    assert x.mtm==[Decimal('-.0019'),Decimal('-.00665'),Decimal('-.02665'),Decimal('-.00855')]
    assert x.max_drawdown==Decimal('.013325')

def test_F2_R1_waits_for_settlement_decision_and_strict_entry():
    rs=flat(mask={164})
    fs=[Funding(ts(3+8*k),Decimal('.0002') if k<=20 else Decimal('-.01')) for k in range(37)]
    assert run_rule(rs,fs,theta_in=Decimal('.0001'),phase_end=300).trips[0].entry_index==165
    assert run_rule(rs,fs,theta_in=Decimal('.0001'),phase_end=300).trips[0].exit_index==244
    assert not run_rule(rs,fs,theta_in=Decimal('.0002'),phase_end=300).trips

def test_F3_exact_random_placement():
    assert bm.placement(241,2,160,202612130000)==[(31,114),(159,236)]
    assert bm.placement(241,2,160,202612130001)==[(28,106),(128,210)]
    assert bm.placement(241,2,143,1) is None

def test_F4_pure_verdict_cases():
    def c(ret,dd=.05,liq=False,rand=True): return {'annualized':Decimal(str(ret)),'max_drawdown':Decimal(str(dd)),'liquidated':liq,'random_pass':rand}
    r0={'BTC':c(.06),'ETH':c(.06)}
    cells={'R1:0.0001':{'BTC':c(.07),'ETH':c(.07)},'R1:0.0002':{'BTC':c(.08),'ETH':c(.08)}}
    assert sel.verdict(cells,r0)['candidate']=='R1:0.0002'
    cells['R1:0.0002']['ETH']['random_pass']=False
    assert 'ETH:random' in sel.verdict(cells,r0)['failing_gates']

def test_F5_integration_report_is_complete_and_deterministic():
    rs=flat(600); report=sel.evaluate_development({'BTC':(rs,[]),'ETH':(rs,[])},seeds=[1,2,3,4,5])
    assert 'R0' in report['pairs']['BTC'] and '3x' in report['pairs']['BTC']
    assert json.dumps(report,sort_keys=True)==json.dumps(sel.evaluate_development({'BTC':(rs,[]),'ETH':(rs,[])},seeds=[1,2,3,4,5]),sort_keys=True)

def test_F6_cli_fixture_end_to_end(tmp_path):
    from okx_lab.funding_carry.__main__ import main
    spot=tmp_path/'spot'; perp=tmp_path/'perp'; out=tmp_path/'out'; spot.mkdir(); perp.mkdir()
    (spot/'manifest.json').write_text('{}'); (perp/'manifest.json').write_text('{}')
    with pytest.raises(SystemExit): main(['evaluate-development','--spot-snapshot',str(spot),'--perpetual-snapshot',str(perp),'--output',str(out),'--spot-hash','bad','--perpetual-hash','bad'])

@pytest.mark.slow
def test_F7_slow_31000_rows():
    pytest.skip('measured separately in the review run')
