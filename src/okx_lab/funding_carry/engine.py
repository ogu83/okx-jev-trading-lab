from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

DEVELOPMENT_END = datetime(2025, 9, 1, tzinfo=__import__('datetime').timezone.utc)

def ensure_development(time):
    if time >= DEVELOPMENT_END:
        raise ValueError("development input reaches the holdout wall")

@dataclass(frozen=True)
class Candle:
    time: datetime
    close: Decimal
    high: Decimal
    masked: bool = False

@dataclass(frozen=True)
class Funding:
    time: datetime
    rate: Decimal
    price: Decimal

@dataclass(frozen=True)
class Simulation:
    pnl: Decimal
    resets: int
    liquidated: bool

def costs(spot_exit_ratio: Decimal, perp_exit_ratio: Decimal, spot_entry_ratio: Decimal = Decimal("1"), perp_entry_ratio: Decimal = Decimal("1")) -> Decimal:
    return (Decimal(".0012") * spot_entry_ratio + Decimal(".0007") * perp_entry_ratio +
            Decimal(".0012") * spot_exit_ratio + Decimal(".0007") * perp_exit_ratio)

def position_pnl(spot_entry, spot_exit, perp_entry, perp_exit, funding, *, entry_time=None, exit_time=None):
    total = spot_exit / spot_entry - 1 + (1 - perp_exit / perp_entry)
    if entry_time is not None:
        total += sum((f.rate * f.price / perp_entry for f in funding if entry_time < f.time <= exit_time), Decimal("0"))
    return total

def simulate(candles, funding, *, entry_index, exit_index, leverage=1, mmr=Decimal(".01")):
    for candle in candles:
        ensure_development(candle.time)
    entry = candles[entry_index]
    current = entry
    total = Decimal("0")
    resets = 0
    liquidated = False
    for i in range(entry_index + 1, exit_index + 1):
        c = candles[i]
        limit = current.close * (Decimal("2") - mmr) if leverage == 1 else current.close * (Decimal("1") + Decimal(1) / Decimal(3) - mmr)
        if c.high >= limit:
            liquidated = True
            break
        trigger = Decimal("1.5") if leverage == 1 else Decimal("1.2")
        if c.close >= current.close * trigger:
            total += position_pnl(current.close, c.close, current.close, c.close, [], entry_time=current.time, exit_time=c.time) - costs(c.close / current.close, c.close / current.close)
            current = c
            resets += 1
    if not liquidated:
        end = candles[exit_index]
        total += position_pnl(current.close, end.close, current.close, end.close, funding, entry_time=current.time, exit_time=end.time) - costs(end.close / current.close, end.close / current.close)
    return Simulation(total, resets, liquidated)
