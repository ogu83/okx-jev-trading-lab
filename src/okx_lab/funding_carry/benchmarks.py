import random
from decimal import Decimal
def annualized_return(net,capital,hours): return net/capital*Decimal(8760)/Decimal(hours)
def max_drawdown(values,capital):
    peak=values[0]; worst=Decimal('0')
    for v in values: peak=max(peak,v); worst=max(worst,peak-v)
    return worst/capital
def compose(phase,hours,n,seed):
    if n<=0 or n*72>hours or hours>phase: return None
    rng=random.Random(seed); extra=hours-72*n; parts=[72]*n
    for _ in range(extra): parts[rng.randrange(n)]+=1
    gaps=phase-hours
    return [(i,x) for i,x in enumerate(parts)] if gaps>=0 else None
def random_timing(phase,n,hours,seed): return compose(phase,hours,n,seed)
def random_passes(candidate,baseline): return sum(candidate>x for x in baseline)>=951
