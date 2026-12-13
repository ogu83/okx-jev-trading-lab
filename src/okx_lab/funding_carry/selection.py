from decimal import Decimal

def select_cell(cells):
    return max(cells, key=lambda c: (c["return"], c["theta_in"]))

def gate(annualized, drawdown, liquidated):
    return annualized > Decimal(".05") and drawdown < Decimal(".10") and not liquidated

def select_and_verdict(cells):
    best = select_cell(cells)
    return best, "ELIGIBLE" if all(c.get("eligible", False) for c in cells if c is best) else "Stage 1c FAIL"
