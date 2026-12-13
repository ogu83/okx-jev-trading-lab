from decimal import Decimal
def select_cell(cells): return max(cells,key=lambda c:(c['return'],c['theta_in']))
def _base(x): return x['return']>Decimal('.05') and x['drawdown']<Decimal('.10') and not x['liquidated']
def decide(r1,r0):
    ratio1=r1['return']/r1['drawdown'] if r1['drawdown'] else r1['return']
    ratio0=r0['return']/r0['drawdown'] if r0['drawdown'] else r0['return']
    if _base(r1) and ratio1>ratio0 and r1.get('random_pass',False): return 'ELIGIBLE'
    if _base(r0): return 'ELIGIBLE'
    return 'Stage 1c FAIL'

def evaluate_development(pairs):
    report={'pairs':{},'cells':{},'verdict':'Stage 1c FAIL','failing_gates':[]}
    r1cells=[]
    from .engine import run_rule
    from .benchmarks import annualized_return, random_baseline, random_passes
    for name,(rows,funding) in sorted(pairs.items()):
        cells={}
        r0=run_rule(rows,funding,rule='R0')
        cells['R0']={'return':annualized_return(r0.pnl,Decimal('2'),len(rows)),'drawdown':r0.max_drawdown,'liquidated':any(t.liquidated for t in r0.trips),'pnl':str(r0.pnl),'trips':len(r0.trips)}
        for theta in (Decimal('.0001'),Decimal('.0002'),Decimal('.0003')):
            x=run_rule(rows,funding,theta_in=theta)
            cell={'return':annualized_return(x.pnl,Decimal('2'),len(rows)),'drawdown':x.max_drawdown,'liquidated':any(t.liquidated for t in x.trips),'pnl':str(x.pnl),'trips':len(x.trips)}
            cells[str(theta)]=cell; r1cells.append((theta,name,cell))
        report['pairs'][name]=cells
    chosen=max((c for t,n,c in r1cells),key=lambda c:c['return'])
    for name,cells in report['pairs'].items():
        r1=max((cells[str(t)] for t in (Decimal('.0001'),Decimal('.0002'),Decimal('.0003'))),key=lambda c:c['return'])
        if not (r1['return']>Decimal('.05') and r1['drawdown']<Decimal('.10') and not r1['liquidated']): report['failing_gates'].append(name+':hurdle_drawdown_liquidation')
    if not report['failing_gates']: report['verdict']='ELIGIBLE'
    return report
