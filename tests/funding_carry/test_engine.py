from datetime import datetime, timedelta, timezone
from decimal import Decimal

from okx_lab.funding_carry.engine import Candle, Funding, costs, position_pnl, simulate

UTC = timezone.utc
def t(h): return datetime(2025, 1, 1, tzinfo=UTC) + timedelta(hours=h)

def test_linear_short_and_basis():
    assert position_pnl(Decimal("1"), Decimal("1"), Decimal("1"), Decimal("2"), []) == Decimal("-1")
    assert position_pnl(Decimal("1"), Decimal("2"), Decimal("1"), Decimal("2"), []) == Decimal("0")

def test_funding_scaling_boundaries_and_negative_rate():
    f = [Funding(t(0), Decimal(".0001"), Decimal("1")), Funding(t(1), Decimal(".0001"), Decimal("1.1")), Funding(t(2), Decimal("-.0001"), Decimal("1"))]
    assert position_pnl(Decimal("1"), Decimal("1"), Decimal("1"), Decimal("1"), f, entry_time=t(1), exit_time=t(2)) == Decimal("-.0001")
    assert position_pnl(Decimal("1"), Decimal("1"), Decimal("1"), Decimal("1"), f, entry_time=t(0), exit_time=t(2)) == Decimal(".00001")

def test_costs_on_fill_notional():
    assert costs(Decimal("1"), Decimal("1.2"), Decimal("1"), Decimal("1.2")) == Decimal(".00428")

def test_reset_and_liquidation():
    candles = [Candle(t(i), Decimal("1.5") if i == 1 else Decimal("1"), Decimal("1.5") if i == 1 else Decimal("1")) for i in range(4)]
    result = simulate(candles, [], entry_index=0, exit_index=3, mmr=Decimal(".01"))
    assert result.resets == 1
    assert not result.liquidated
    candles[2] = Candle(t(2), Decimal("1.9"), Decimal("1.99"))
    assert simulate(candles, [], entry_index=0, exit_index=3, mmr=Decimal(".01")).liquidated

def test_three_x_reset_and_liquidation():
    candles = [Candle(t(0), Decimal("1"), Decimal("1")), Candle(t(1), Decimal("1.2"), Decimal("1.2")), Candle(t(2), Decimal("1"), Decimal("1"))]
    result = simulate(candles, [], entry_index=0, exit_index=2, leverage=3, mmr=Decimal(".01"))
    assert result.resets == 1
