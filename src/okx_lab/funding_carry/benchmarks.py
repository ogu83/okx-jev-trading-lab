import random
from decimal import Decimal

def annualized_return(net_pnl, capital, development_hours):
    return net_pnl / capital * Decimal(8760) / Decimal(development_hours)

def max_drawdown(cumulative_mtm, capital):
    peak = cumulative_mtm[0]
    worst = Decimal("0")
    for value in cumulative_mtm:
        peak = max(peak, value)
        worst = max(worst, peak - value)
    return worst / capital

def random_timing(phase_hours, trips, seed):
    rng = random.Random(seed)
    if trips <= 0: return []
    points = sorted(rng.sample(range(1, phase_hours), min(2 * trips, phase_hours - 1)))
    return points[:trips]

def random_passes(candidate, baseline):
    return sum(candidate > value for value in baseline) >= 951
