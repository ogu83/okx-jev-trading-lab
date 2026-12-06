from dataclasses import replace

import pytest

from okx_lab.signal_dataset.features import FEATURE_ALLOWLIST, build_features
from okx_lab.signal_dataset.inputs import INSTRUMENTS, Inputs
from test_features import make_hours


@pytest.mark.parametrize("masked", [True, False])
def test_peer_masked_or_missing_intermediate_hour_nulls_only_affected_return(masked):
    own, peer = (make_hours(inst) for inst in INSTRUMENTS)
    if masked:
        peer[10] = replace(peer[10], masked=True)
    else:
        del peer[10]
    inputs = Inputs(dict(zip(INSTRUMENTS, (own, peer))), dict.fromkeys(INSTRUMENTS, ()), {}, "", {})
    result = build_features(inputs)
    row = result[INSTRUMENTS[0]][own[24].decision_utc]
    assert row["other_swap_return_24h"] is None
    assert row["other_swap_return_1h"] == 0
    assert row["return_24h"] == 0
    assert result[INSTRUMENTS[1]][own[24].decision_utc]["other_swap_return_24h"] == 0
    null_peer = result[INSTRUMENTS[0]][own[10].decision_utc]
    assert null_peer["other_swap_return_1h"] is None
    if masked:
        assert all(v is None for v in result[INSTRUMENTS[1]][own[10].decision_utc].values())


def test_calendar_uses_decision_time_and_exact_allowlist():
    hours = {inst: make_hours(inst) for inst in INSTRUMENTS}
    result = build_features(Inputs(hours, dict.fromkeys(INSTRUMENTS, ()), {}, "", {}))
    first = INSTRUMENTS[0]
    row = result[first][hours[first][23].decision_utc]
    assert (row["hour_of_day_utc"], row["day_of_week_utc"]) == (0, 0)
    assert set(row) == set(FEATURE_ALLOWLIST) == {
        "return_1h", "return_4h", "return_24h", "range_fraction_1h", "realized_volatility_24h",
        "volume_ratio_24h", "range_ratio_24h", "last_realized_funding_rate",
        "other_swap_return_1h", "other_swap_return_24h", "hour_of_day_utc", "day_of_week_utc",
    }
