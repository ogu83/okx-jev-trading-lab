from decimal import Decimal
def select_cell(cells): return max(cells,key=lambda c:(c['return'],c['theta_in']))
def _base(x): return x['return']>Decimal('.05') and x['drawdown']<Decimal('.10') and not x['liquidated']
def decide(r1,r0):
    ratio1=r1['return']/r1['drawdown'] if r1['drawdown'] else r1['return']
    ratio0=r0['return']/r0['drawdown'] if r0['drawdown'] else r0['return']
    if _base(r1) and ratio1>ratio0 and r1.get('random_pass',False): return 'ELIGIBLE'
    if _base(r0): return 'ELIGIBLE'
    return 'Stage 1c FAIL'
