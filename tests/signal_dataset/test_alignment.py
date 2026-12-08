from dataclasses import replace

import pytest

from okx_lab.signal_dataset.features import FEATURE_ALLOWLIST, FEATURE_ALLOWLIST_V2, build_features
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


@pytest.mark.parametrize("masked", [True, False])
def test_v2_peer_4h_and_return_spread_24h_propagate_peer_and_own_nulls_independently(masked):
    own, peer = (make_hours(inst, count=30) for inst in INSTRUMENTS)
    if masked:
        peer[22] = replace(peer[22], masked=True)
    else:
        del peer[22]
    inputs = Inputs(dict(zip(INSTRUMENTS, (own, peer))), dict.fromkeys(INSTRUMENTS, ()), {}, "", {})
    result = build_features(inputs, schema_version=2)

    # At index 24 (lag from masked/missing peer[22] is 2 hours <= 4h): peer 4h and 24h are null, peer 1h is valid
    at_24 = result[INSTRUMENTS[0]][own[24].decision_utc]
    assert tuple(at_24.keys()) == FEATURE_ALLOWLIST_V2
    assert at_24["return_4h"] == 0.0
    assert at_24["return_24h"] == 0.0
    assert at_24["other_swap_return_1h"] == 0.0
    assert at_24["other_swap_return_4h"] is None
    assert at_24["other_swap_return_24h"] is None
    assert at_24["return_spread_24h"] is None

    # At index 27 (lag from peer[22] is 5 hours > 4h, <= 24h): peer 4h recovers while peer 24h and spread stay null
    at_27 = result[INSTRUMENTS[0]][own[27].decision_utc]
    assert at_27["other_swap_return_4h"] == 0.0
    assert at_27["other_swap_return_24h"] is None
    assert at_27["return_spread_24h"] is None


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
