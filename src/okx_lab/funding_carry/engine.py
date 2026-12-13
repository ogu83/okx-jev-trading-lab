from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from bisect import bisect_right

WALL=datetime(2025,9,1,tzinfo=timezone.utc)
ENTRY_COST=Decimal('.0019')
@dataclass(frozen=True)
class Row:
    time: datetime; spot_close: Decimal; perp_close: Decimal; perp_high: Decimal; masked: bool=False
@dataclass(frozen=True)
class Funding:
    settlement_time: datetime; rate: Decimal
@dataclass
class Trip:
    entry_index:int; exit_index:int; pnl:Decimal; basis:Decimal; funding:Decimal; costs:Decimal; resets:int=0; liquidated:bool=False
@dataclass
class RuleResult:
    trips:list; mtm:list; max_drawdown:Decimal; pnl:Decimal

def development_guard(time):
    if time >= WALL: raise ValueError('development input reaches the holdout wall')

def _valid(rows,i):
    while i < len(rows) and rows[i].masked: i += 1
    return i

def _funding(rows, funding, start, end, perp_entry=None):
    total=Decimal('0')
    times=[r.time for r in rows]
    for f in funding:
        if start < f.settlement_time <= end:
            j=bisect_right(times,f.settlement_time)-1
            while j>=0 and rows[j].masked: j-=1
            if j>=0: total += f.rate*rows[j].perp_close/perp_entry
    return total

def _segment(rows,funding,a,b):
    e,x=rows[a],rows[b]
    spot=e.spot_close; perp=e.perp_close
    sr=x.spot_close/spot; pr=x.perp_close/perp
    fund=_funding(rows,funding,e.time,x.time,perp)
    basis=sr-1 + 1-pr
    c=ENTRY_COST+Decimal('.0012')*sr+Decimal('.0007')*pr
    return basis+fund-c,basis,fund,c

def simulate_trip(rows,funding,entry_index,exit_index,leverage=1,mmr=Decimal('.01')):
    a=_valid(rows,entry_index); end=_valid(rows,exit_index)
    if end>=len(rows): end=len(rows)-1
    bank=Decimal('0'); basis=Decimal('0'); fund=Decimal('0'); cost=Decimal('0'); resets=0; liquid=False
    while a < end:
        e=rows[a]; trigger=Decimal('1.5') if leverage==1 else Decimal('1.2')
        liq=e.perp_close*(Decimal('2')-mmr) if leverage==1 else e.perp_close*(Decimal('1')+Decimal(1)/3-mmr)
        cut=None
        for i in range(a+1,end+1):
            if rows[i].masked: continue
            if rows[i].perp_high >= liq:
                x=rows[i]; seg,b,f,c=_segment(rows,funding,a,i)
                margin=Decimal('-1') if leverage==1 else -Decimal(1)/3
                spot_pnl=x.spot_close/e.spot_close-1
                perp_pnl=margin
                bank += spot_pnl+perp_pnl+f-c; basis+=spot_pnl+perp_pnl; fund+=f; cost+=c; liquid=True; cut=i; break
            if rows[i].perp_close >= e.perp_close*trigger:
                x=rows[i]; seg,b,f,c=_segment(rows,funding,a,i)
                bank+=seg; basis+=b; fund+=f; cost+=c; resets+=1; a=i; cut=i; break
        if liquid or cut is None: break
    if not liquid:
        seg,b,f,c=_segment(rows,funding,a,end); bank+=seg; basis+=b; fund+=f; cost+=c
    return Trip(_valid(rows,entry_index),end,bank,basis,fund,cost,resets,liquid)

def _mtm(rows,funding,trips,capital):
    vals=[]
    for i,r in enumerate(rows):
        total=sum((t.pnl for t in trips if t.exit_index<=i),Decimal('0'))
        for t in trips:
            if t.entry_index<=i<t.exit_index:
                e=rows[t.entry_index]
                j=i
                while j>t.entry_index and rows[j].masked: j-=1
                total += rows[j].spot_close/e.spot_close-1 + 1-rows[j].perp_close/e.perp_close - ENTRY_COST + _funding(rows,funding,e.time,rows[j].time,e.perp_close)
        vals.append(total)
    peak=Decimal('0'); dd=Decimal('0')
    for v in vals: peak=max(peak,v); dd=max(dd,peak-v)
    return vals,dd/capital

def _r0_mtm(rows,funding,trip,capital):
    vals=[]; bank=Decimal('0'); a=trip.entry_index; last=trip.exit_index
    for i in range(len(rows)):
        if i<a: vals.append(Decimal('0')); continue
        if rows[i].masked: vals.append(bank); continue
        if i<last and rows[i].perp_close>=rows[a].perp_close*Decimal('1.5'):
            b,_,_,_= _segment(rows,funding,a,i); bank+=b; a=i
        j=i
        while j>a and rows[j].masked: j-=1
        e=rows[a]; sr=rows[j].spot_close/e.spot_close-1; pr=1-rows[j].perp_close/e.perp_close
        vals.append(trip.pnl if i==last else bank+sr+pr-ENTRY_COST+_funding(rows,funding,e.time,rows[j].time,e.perp_close))
    peak=Decimal('0'); dd=Decimal('0')
    for v in vals: peak=max(peak,v); dd=max(dd,peak-v)
    return vals,dd/capital

def run_rule(rows,funding,rule='R1',theta_in=Decimal('.0001'),phase_end=None,leverage=1):
    for r in rows: development_guard(r.time)
    last=len(rows)-1 if phase_end is None else phase_end
    if rule=='R0':
        a=_valid(rows,0); trips=[simulate_trip(rows,funding,a,last,leverage=leverage)]
    else:
        trips=[]; open_i=None
        decisions={next((j for j in range(bisect_right([x.time for x in rows],f.settlement_time),last+1) if not rows[j].masked),None) for f in funding if f.settlement_time <= rows[last].time}
        for i,r in enumerate(rows[:last+1]):
            if r.masked: continue
            if i not in decisions: continue
            prior=[f.rate for f in funding if f.settlement_time < r.time]
            m=sum(prior[-21:],Decimal('0'))/Decimal(21) if len(prior)>=21 else None
            if open_i is None and m is not None and m>theta_in: open_i=i
            elif open_i is not None and m is not None and m<=0 and i-open_i>=72:
                trips.append(simulate_trip(rows,funding,open_i,i,leverage=leverage)); open_i=None
        if open_i is not None: trips.append(simulate_trip(rows,funding,open_i,last,leverage=leverage))
    capital=Decimal('2') if leverage==1 else Decimal(4)/Decimal(3)
    mtm,dd=(_r0_mtm(rows,funding,trips[0],capital) if rule=='R0' and trips else _mtm(rows,funding,trips,capital))
    return RuleResult(trips,mtm,dd,sum((t.pnl for t in trips),Decimal('0')))
