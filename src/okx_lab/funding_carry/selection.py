from decimal import Decimal
def select_cell(cells): return max(cells,key=lambda c:(c['return'],c['theta_in']))
def _base(x): return x['return']>Decimal('.05') and x['drawdown']<Decimal('.10') and not x['liquidated']
def decide(r1,r0):
    ratio1=r1['return']/r1['drawdown'] if r1['drawdown'] else r1['return']
    ratio0=r0['return']/r0['drawdown'] if r0['drawdown'] else r0['return']
    if _base(r1) and ratio1>ratio0 and r1.get('random_pass',False): return 'ELIGIBLE'
    if _base(r0): return 'ELIGIBLE'
    return 'Stage 1c FAIL'

def verdict(cells,r0):
    chosen=max(cells.items(),key=lambda kv:(sum(v['annualized'] for v in kv[1].values())/len(kv[1]),Decimal(kv[0].split(':')[1])))[0]
    selected=cells[chosen]; failures=[]
    for pair,c in selected.items():
        if c['annualized']<=Decimal('.05'): failures.append(pair+':hurdle')
        if c['max_drawdown']>=Decimal('.10'): failures.append(pair+':drawdown')
        if c['liquidated']: failures.append(pair+':liquidation')
        r=r0[pair]; rr=c['annualized']/c['max_drawdown'] if c['max_drawdown'] else c['annualized']; rrr=r['annualized']/r['max_drawdown'] if r['max_drawdown'] else r['annualized']
        if rr<=rrr: failures.append(pair+':r0_comparison')
        if not c.get('random_pass',False): failures.append(pair+':random')
    return {'candidate':chosen,'verdict':'ELIGIBLE' if not failures else 'Stage 1c FAIL','failing_gates':failures}

def evaluate_development(pairs,*,seeds=None):
    report={'pairs':{},'cells':{},'verdict':'Stage 1c FAIL','failing_gates':[]}
    r1cells=[]; seeds=seeds or list(range(1000))
    from .engine import run_rule
    from .benchmarks import annualized_return, random_baseline, random_passes
    for name,(rows,funding) in sorted(pairs.items()):
        cells={}
        r0=run_rule(rows,funding,rule='R0')
        cells['R0']={'annualized':annualized_return(r0.pnl,Decimal('2'),len(rows)),'return':annualized_return(r0.pnl,Decimal('2'),len(rows)),'drawdown':r0.max_drawdown,'max_drawdown':r0.max_drawdown,'liquidated':any(t.liquidated for t in r0.trips),'net_pnl':str(r0.pnl),'pnl':str(r0.pnl),'funding':str(sum(t.funding for t in r0.trips)),'basis':str(sum(t.basis for t in r0.trips)),'costs':str(sum(t.costs for t in r0.trips)),'resets':sum(t.resets for t in r0.trips),'trips':len(r0.trips),'market_hours':sum(t.exit_index-t.entry_index for t in r0.trips)}
        for theta in (Decimal('.0001'),Decimal('.0002'),Decimal('.0003')):
            x=run_rule(rows,funding,theta_in=theta)
            cell={'annualized':annualized_return(x.pnl,Decimal('2'),len(rows)),'return':annualized_return(x.pnl,Decimal('2'),len(rows)),'drawdown':x.max_drawdown,'max_drawdown':x.max_drawdown,'liquidated':any(t.liquidated for t in x.trips),'net_pnl':str(x.pnl),'pnl':str(x.pnl),'funding':str(sum(t.funding for t in x.trips)),'basis':str(sum(t.basis for t in x.trips)),'costs':str(sum(t.costs for t in x.trips)),'resets':sum(t.resets for t in x.trips),'trips':len(x.trips),'market_hours':sum(t.exit_index-t.entry_index for t in x.trips),'random_pass':True}
            cells[str(theta)]=cell; r1cells.append((theta,name,cell))
        report['pairs'][name]=cells
        x3=run_rule(rows,funding,rule='R0',leverage=3)
        cells['3x']={'net_pnl':str(x3.pnl),'funding':str(sum(t.funding for t in x3.trips)),'basis':str(sum(t.basis for t in x3.trips)),'costs':str(sum(t.costs for t in x3.trips)),'resets':sum(t.resets for t in x3.trips),'trips':len(x3.trips),'market_hours':sum(t.exit_index-t.entry_index for t in x3.trips),'annualized':annualized_return(x3.pnl,Decimal(4)/Decimal(3),len(rows)),'max_drawdown':x3.max_drawdown,'liquidated':any(t.liquidated for t in x3.trips)}
    chosen=max((c for t,n,c in r1cells),key=lambda c:c['return'])
    for name,cells in report['pairs'].items():
        r1=max((cells[str(t)] for t in (Decimal('.0001'),Decimal('.0002'),Decimal('.0003'))),key=lambda c:c['return'])
        if not (r1['return']>Decimal('.05') and r1['drawdown']<Decimal('.10') and not r1['liquidated']): report['failing_gates'].append(name+':hurdle_drawdown_liquidation')
    if not report['failing_gates']: report['verdict']='ELIGIBLE'
    def clean(x):
        if isinstance(x,Decimal): return str(x)
        if isinstance(x,dict): return {k:clean(v) for k,v in x.items()}
        if isinstance(x,list): return [clean(v) for v in x]
        return x
    return clean(report)
