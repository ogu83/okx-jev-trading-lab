import random
from decimal import Decimal
from .engine import simulate_trip, FundingIndex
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
def placement(phase,n,hours,seed):
    if n*72>hours or hours>phase: return None
    rng=random.Random(seed); extra=hours-72*n
    bars=sorted(rng.sample(range(extra+n-1),n-1)) if n>1 else []
    bounds=[-1]+bars+[extra+n-1]; durations=[72+bounds[i+1]-bounds[i]-1 for i in range(n)]
    G=phase-hours; gb=sorted(rng.sample(range(G+n),n)) if n else []
    gbounds=[-1]+gb+[G+n]; gaps=[gbounds[i+1]-gbounds[i]-1 for i in range(n+1)]
    out=[]; cursor=0
    for i,d in enumerate(durations):
        start=sum(gaps[:i+1])+sum(durations[:i]); out.append((start,start+d))
    return out
def random_baseline(rows,funding,n,hours,seeds,leverage=1):
    phase=len(rows)-1
    if n*72>hours or hours>phase: return None
    funding=FundingIndex(rows,funding) if not isinstance(funding,FundingIndex) else funding
    out=[]
    for seed in seeds:
        plan=placement(phase,n,hours,seed); trips=[]
        for start,end in plan:
            trips.append(simulate_trip(rows,funding,start,end,leverage=leverage))
        total=sum((t.pnl for t in trips),Decimal('0'))
        capital=Decimal('2') if leverage==1 else Decimal(4)/Decimal(3)
        out.append(total/capital*Decimal(8760)/Decimal(phase))
    return out
