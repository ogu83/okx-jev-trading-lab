from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import time
import pytest

from okx_lab.funding_carry.engine import Row, Funding, run_rule
from okx_lab.funding_carry.benchmarks import placement, random_baseline
from okx_lab.funding_carry.selection import verdict, evaluate_development

def at(i): return datetime(2023, 1, 1, tzinfo=timezone.utc) + timedelta(hours=i)
def flat(n): return [Row(at(i), Decimal(100), Decimal(100), Decimal(100)) for i in range(n)]

def test_G1_r1_reset_mtm():
    rows = flat(301); rows[164] = Row(at(164), Decimal(100), Decimal(100), Decimal(100), True)
    for i in range(200, 301):
        p = Decimal(153 if i == 210 else 150)
        rows[i] = Row(at(i), Decimal(150), p, p)
    funding = [Funding(at(3 + 8*k), Decimal('.0002') if k <= 20 else Decimal('-.01')) for k in range(37)]
    result = run_rule(rows, funding, theta_in=Decimal('.0001'))
    assert [(t.entry_index, t.exit_index) for t in result.trips] == [(165, 244)]
    assert result.mtm[210] == Decimal('-.07665')

def test_G2_baseline_uses_last_index_as_phase_hours():
    rows = flat(241)
    result = random_baseline(rows, [], 2, 160, [202612130000, 202612130001])
    assert result is not None
    assert placement(len(rows)-1, 2, 160, 202612130000) == [(31, 114), (159, 236)]
    assert placement(len(rows)-1, 2, 160, 202612130001) == [(28, 106), (128, 210)]
    assert result == [Decimal('-.02774'), Decimal('-.02774')]

def test_G3_verdict_fallback_and_random():
    def metric(ret, dd='.05'):
        return {'annualized': Decimal(ret), 'max_drawdown': Decimal(dd), 'liquidated': False}
    r0 = {'BTC': metric('.06'), 'ETH': metric('.06')}
    cells = {'R1:0.0001': {'BTC':metric('.07'),'ETH':metric('.07')}, 'R1:0.0002': {'BTC':metric('.08'),'ETH':metric('.08')}}
    assert verdict(cells, r0, {'BTC':True,'ETH':True}) == {'candidate':'R1:0.0002','verdict':'ELIGIBLE','failing_gates':[]}
    assert verdict(cells, r0, {'BTC':True,'ETH':False}) == {'candidate':'R1:0.0002','verdict':'Stage 1c FAIL','failing_gates':['ETH:random']}
    cells['R1:0.0002']['BTC']['max_drawdown'] = Decimal('.09')
    assert verdict(cells, r0, {'BTC':True,'ETH':True}) == {'candidate':'R0','verdict':'ELIGIBLE','failing_gates':[]}
    r0['ETH']['annualized'] = Decimal('.05')
    assert verdict(cells, r0, {'BTC':True,'ETH':True}) == {'candidate':'R0','verdict':'Stage 1c FAIL','failing_gates':['ETH:hurdle']}
    cells['R1:0.0002']['BTC'] = metric('.07'); cells['R1:0.0002']['ETH'] = metric('.07')
    assert verdict(cells, {'BTC':metric('.01'),'ETH':metric('.01')}, {'BTC':True,'ETH':True})['candidate'] == 'R1:0.0002'

def test_G4_evaluation_wires_baseline_and_sensitivities():
    rows = flat(701)
    funding = [Funding(at(i), Decimal('.0002') if i < 400 else Decimal('-.01')) for i in range(3, 700, 8)]
    pairs = {'BTC':(rows,funding), 'ETH':(rows,funding)}
    report = evaluate_development(pairs, seeds=list(range(20)), required_beats=10)
    for pair in pairs:
        assert all(key in report['pairs'][pair] for key in ('R0','R1:0.0001','R1:0.0002','R1:0.0003'))
        for cell in report['pairs'][pair].values():
            assert '3x' in cell
            for key in ('net_pnl','funding','basis','costs','resets','trips','market_hours','annualized','max_drawdown','liquidated'):
                assert key in cell['1x']
    assert report == json.loads(json.dumps(report,sort_keys=True))
    assert json.dumps(report,sort_keys=True) == json.dumps(evaluate_development(pairs,seeds=list(range(20)),required_beats=10),sort_keys=True)

def test_G5_cli_loads_fixture_data(tmp_path):
    from okx_lab.funding_carry.__main__ import main
    spot=tmp_path/'spot'; perp=tmp_path/'perp'; output=tmp_path/'out'; spot.mkdir(); perp.mkdir()
    for path in (spot,perp): (path/'manifest.json').write_text('{}')
    import hashlib
    digest=hashlib.sha256(b'{}').hexdigest()
    with pytest.raises((ValueError,FileNotFoundError,SystemExit)):
        main(['evaluate-development','--spot-snapshot',str(spot),'--perpetual-snapshot',str(perp),'--output',str(output),'--spot-hash',digest,'--perpetual-hash',digest])

@pytest.mark.slow
def test_F7_31000_rows_under_120_seconds():
    rows=[Row(datetime(2021,1,1,tzinfo=timezone.utc)+timedelta(hours=i),Decimal(100),Decimal(100),Decimal(100)) for i in range(31000)]
    start=time.perf_counter()
    evaluate_development({'BTC':(rows,[]),'ETH':(rows,[])},seeds=list(range(50)),required_beats=48)
    assert time.perf_counter()-start < 120
