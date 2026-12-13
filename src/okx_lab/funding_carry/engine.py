from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from bisect import bisect_right
from bisect import bisect_left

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

class FundingIndex:
    def __init__(self,rows,events):
        self.events=tuple(sorted(events,key=lambda f:f.settlement_time))
        valid=[r for r in rows if not r.masked]
        valid_times=[r.time for r in valid]
        self.times=[]; self.prefix=[Decimal(0)]
        for event in self.events:
            i=bisect_right(valid_times,event.settlement_time)-1
            self.times.append(event.settlement_time)
            self.prefix.append(self.prefix[-1]+(event.rate*valid[i].perp_close if i>=0 else Decimal(0)))
    def __iter__(self): return iter(self.events)
    def __bool__(self): return bool(self.events)
    def accrued(self,start,end,perp_entry):
        return (self.prefix[bisect_right(self.times,end)]-self.prefix[bisect_right(self.times,start)])/perp_entry

def development_guard(time):
    if time >= WALL: raise ValueError('development input reaches the holdout wall')

def _valid(rows,i):
    while i < len(rows) and rows[i].masked: i += 1
    return i

def _funding(rows, funding, start, end, perp_entry=None):
    total=Decimal('0')
    if not funding or start>=end: return total
    if isinstance(funding,FundingIndex): return funding.accrued(start,end,perp_entry)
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

def _trip_mtm(rows,funding,trip,leverage=1):
    """Mark each segment; a reset banks the old segment and pays new entry costs."""
    marks={}; bank=Decimal(0); entry=trip.entry_index
    trigger=Decimal('1.5') if leverage==1 else Decimal('1.2')
    limit_ratio=Decimal(2)-Decimal('.01') if leverage==1 else Decimal(1)+Decimal(1)/3-Decimal('.01')
    for i in range(entry,trip.exit_index+1):
        row=rows[i]
        if row.masked:
            marks[i]=marks.get(i-1,bank-ENTRY_COST)
            continue
        if i>entry:
            if row.perp_high>=rows[entry].perp_close*limit_ratio:
                marks[i]=trip.pnl; break
            if row.perp_close>=rows[entry].perp_close*trigger:
                bank+=_segment(rows,funding,entry,i)[0]
                entry=i
        e=rows[entry]
        mark=bank+row.spot_close/e.spot_close-1+1-row.perp_close/e.perp_close
        mark+=_funding(rows,funding,e.time,row.time,e.perp_close)-ENTRY_COST
        marks[i]=trip.pnl if i==trip.exit_index else mark
    return marks

def _cell_mtm(rows,funding,trips,capital,leverage=1):
    marks=[Decimal(0)]*len(rows); bank=Decimal(0); by_entry={t.entry_index:t for t in trips}
    active=None; active_marks={}
    for i in range(len(rows)):
        if i in by_entry:
            active=by_entry[i]; active_marks=_trip_mtm(rows,funding,active,leverage)
        if active is not None and i in active_marks:
            marks[i]=bank+active_marks[i]
            if i==active.exit_index:
                bank+=active.pnl; active=None
        else: marks[i]=bank
    peak=Decimal(0); drawdown=Decimal(0)
    for value in marks:
        peak=max(peak,value); drawdown=max(drawdown,peak-value)
    return marks,drawdown/capital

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
    funding=FundingIndex(rows,funding) if not isinstance(funding,FundingIndex) else funding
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
    mtm,dd=_cell_mtm(rows,funding,trips,capital,leverage)
    return RuleResult(trips,mtm,dd,sum((t.pnl for t in trips),Decimal('0')))
