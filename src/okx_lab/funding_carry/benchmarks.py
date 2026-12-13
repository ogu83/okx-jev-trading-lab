import random
from decimal import Decimal
from .engine import simulate_trip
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
def random_baseline(rows,funding,n,hours,seeds,leverage=1):
    phase=len(rows)
    if n*72>hours or hours>phase: return None
    out=[]
    for seed in seeds:
        plan=compose(phase,hours,n,seed)
        cursor=0; trips=[]
        for _,duration in plan:
            start=cursor; end=min(start+duration,phase-1)
            trips.append(simulate_trip(rows,funding,start,end,leverage=leverage)); cursor=end+1
        total=sum((t.pnl for t in trips),Decimal('0'))
        capital=Decimal('2') if leverage==1 else Decimal(4)/Decimal(3)
        out.append(total/capital*Decimal(8760)/Decimal(phase))
    return out
