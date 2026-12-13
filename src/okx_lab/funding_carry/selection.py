"""Stage 1c development selection and reporting."""
from decimal import Decimal
from .engine import run_rule
from .benchmarks import annualized_return, random_baseline

THRESHOLDS=(Decimal('.0001'),Decimal('.0002'),Decimal('.0003'))
def select_cell(cells): return max(cells,key=lambda c:(c['return'],c['theta_in']))
def _base(m): return m['annualized']>Decimal('.05') and m['max_drawdown']<Decimal('.10') and not m['liquidated']
def _risk(m): return m['annualized']/m['max_drawdown'] if m['max_drawdown'] else m['annualized']
def decide(r1,r0):
    def legacy(m): return {'annualized':m.get('annualized',m.get('return')),'max_drawdown':m.get('max_drawdown',m.get('drawdown')),'liquidated':m['liquidated']}
    a=legacy(r1); b=legacy(r0)
    if _base(a) and _risk(a)>_risk(b) and r1.get('random_pass',False): return 'ELIGIBLE'
    return 'ELIGIBLE' if _base(b) else 'Stage 1c FAIL'

def verdict(r1_cells,r0_cells,random_results=None):
    random_results=random_results or {}
    chosen=max(r1_cells,key=lambda key:(sum(m['annualized'] for m in r1_cells[key].values())/len(r1_cells[key]),Decimal(key.split(':')[1])))
    selected=r1_cells[chosen]
    r1_ok=all(_base(m) and _risk(m)>_risk(r0_cells[p]) for p,m in selected.items())
    candidate=chosen if r1_ok else 'R0'
    failures=[]
    for pair in sorted(selected):
        m=selected[pair] if r1_ok else r0_cells[pair]
        if m['annualized']<=Decimal('.05'): failures.append(pair+':hurdle')
        if m['max_drawdown']>=Decimal('.10'): failures.append(pair+':drawdown')
        if m['liquidated']: failures.append(pair+':liquidation')
        if r1_ok and not random_results.get(pair,False): failures.append(pair+':random')
    return {'candidate':candidate,'verdict':'ELIGIBLE' if not failures else 'Stage 1c FAIL','failing_gates':failures}

def _metrics(run,hours,leverage):
    trips=run.trips
    return {'net_pnl':str(run.pnl),'funding':str(sum((t.funding for t in trips),Decimal(0))),
            'basis':str(sum((t.basis for t in trips),Decimal(0))),
            'costs':str(sum((t.costs for t in trips),Decimal(0))),
            'resets':sum(t.resets for t in trips),'trips':len(trips),
            'market_hours':sum(t.exit_index-t.entry_index for t in trips),
            'annualized':str(annualized_return(run.pnl,Decimal(2) if leverage==1 else Decimal(4)/3,hours)),
            'max_drawdown':str(run.max_drawdown),'liquidated':any(t.liquidated for t in trips)}

def evaluate_development(pairs,*,seeds=None,required_beats=951):
    if seeds is None: seeds=range(202612130000,202612131000)
    seeds=tuple(seeds)
    report={'pairs':{},'random':{}}; cells={}; r0={}; runs={}
    for pair,(rows,funding) in sorted(pairs.items()):
        hours=max(1,len(rows)-1)
        report['pairs'][pair]={}
        for key,theta in [('R0',None)]+[(f'R1:{t}',t) for t in THRESHOLDS]:
            run1=run_rule(rows,funding,rule='R0' if theta is None else 'R1',theta_in=theta or THRESHOLDS[0])
            run3=run_rule(rows,funding,rule='R0' if theta is None else 'R1',theta_in=theta or THRESHOLDS[0],leverage=3)
            report['pairs'][pair][key]={'1x':_metrics(run1,hours,1),'3x':_metrics(run3,hours,3)}
            runs[pair,key]=run1
            metric={'annualized':annualized_return(run1.pnl,Decimal(2),hours),'max_drawdown':run1.max_drawdown,'liquidated':any(t.liquidated for t in run1.trips)}
            if theta is None: r0[pair]=metric
            else: cells.setdefault(key,{})[pair]=metric
    selected=max(cells,key=lambda key:(sum(m['annualized'] for m in cells[key].values())/len(cells[key]),Decimal(key.split(':')[1])))
    random_result={}
    for pair,(rows,funding) in sorted(pairs.items()):
        run=runs[pair,selected]; n=len(run.trips); H=sum(t.exit_index-t.entry_index for t in run.trips)
        baseline=random_baseline(rows,funding,n,H,seeds) if n else None
        count=sum(cells[selected][pair]['annualized']>x for x in baseline) if baseline is not None else 0
        report['random'][pair]={'trips':n,'market_hours':H,'beaten':count,'baseline_infeasible':baseline is None}
        random_result[pair]=baseline is not None and count>=required_beats
    report.update(verdict(cells,r0,random_result))
    for pair in report['pairs']:
        report['pairs'][pair]['3x']=report['pairs'][pair]['R0']['3x']
    return report
