from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from okx_lab.signal_dataset.features import same_swap_features
from okx_lab.signal_dataset.inputs import Funding, HOUR, Hour


def make_hours(inst="BTC-USDT-SWAP"):
    start = datetime(2022, 12, 18, tzinfo=UTC)
    return [Hour(inst, start + i * HOUR, ohlc=(Decimal(100), Decimal(101), Decimal(99), Decimal(100)),
                 volume_usdt=Decimal(10)) for i in range(27)]


def test_rolling_ratios_use_previous_hours_and_propagate_nulls():
    hours = make_hours()
    hours[24] = replace(hours[24], volume_usdt=Decimal(20),
                        ohlc=(Decimal(100), Decimal(104), Decimal(98), Decimal(100)))
    now = hours[24].decision_utc
    result = same_swap_features(hours, [])[now]
    assert result["volume_ratio_24h"] == 2
    assert result["range_ratio_24h"] == 3
    assert result["realized_volatility_24h"] == 0
    assert same_swap_features(hours, [])[hours[23].decision_utc]["volume_ratio_24h"] is None
    for broken in (hours[:10]+hours[11:], [replace(x, volume_usdt=Decimal(0)) if i < 24 else x
                                          for i,x in enumerate(hours)]):
        assert same_swap_features(broken, [])[now]["volume_ratio_24h"] is None
    hours[10] = replace(hours[10], masked=True)
    result = same_swap_features(hours, [])[now]
    assert result["return_24h"] is None
    assert result["range_ratio_24h"] is None
    assert result["return_1h"] == 0
    assert all(v is None for v in same_swap_features(hours, [])[hours[10].decision_utc].values())


def test_actual_settlement_must_precede_decision_and_future_changes_do_not_leak():
    hours = make_hours()
    decision = hours[18].decision_utc
    delayed = Funding(decision - timedelta(minutes=6), Decimal("0.001"))
    exact = Funding(decision, Decimal("0.003"))
    result = same_swap_features(hours, [exact, delayed])
    assert result[hours[17].decision_utc]["last_realized_funding_rate"] is None
    assert result[decision]["last_realized_funding_rate"] == 0.001
    assert result[decision + HOUR]["last_realized_funding_rate"] == 0.003
    hours[19] = replace(hours[19], volume_usdt=Decimal(999))
    assert same_swap_features(hours, [delayed, replace(exact, realized_rate=Decimal(9))])[decision] == result[decision]
