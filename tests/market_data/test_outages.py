from datetime import UTC, datetime
from decimal import Decimal

import pytest

from okx_lab.market_data.outages import (
    DEFAULT_OUTAGES,
    OutageRecord,
    classify_hourly_row_for_consumer,
    evaluate_outages,
    outage_list_canonical_digest,
)


def utc_ms(iso: str) -> int:
    return int(datetime.fromisoformat(iso).astimezone(UTC).timestamp() * 1000)


OKX_NOTICE = "https://www.okx.com/support/hc/en-us/articles/11552626661901"


def test_exact_12h_continuous_and_24h_total_limits_pass_while_one_minute_overruns_fail():
    w_start = utc_ms("2023-01-01T00:00:00+00:00")
    w_end = utc_ms("2023-02-01T00:00:00+00:00")
    hour = 3_600_000
    minute = 60_000

    # 1. Exact 12h continuous outage passes; 12h + 1m fails.
    exact_12h = [
        OutageRecord(
            outage_id="g1",
            start_ms=w_start + hour,
            end_ms=w_start + 13 * hour,
            inst_ids=("BTC-USDT-SWAP", "ETH-USDT-SWAP"),
            activity="trading",
            source=OKX_NOTICE,
        )
    ]
    res_12h = evaluate_outages(outages=exact_12h, window_start_ms=w_start, window_end_ms=w_end)
    assert res_12h["valid"] is True
    assert res_12h["longest_continuous_minutes"] == 720
    assert res_12h["total_outage_minutes"] == 720

    over_12h = [
        OutageRecord(
            outage_id="g1-over",
            start_ms=w_start + hour,
            end_ms=w_start + 13 * hour + minute,
            inst_ids=("BTC-USDT-SWAP", "ETH-USDT-SWAP"),
            activity="trading",
            source=OKX_NOTICE,
        )
    ]
    res_12h_over = evaluate_outages(outages=over_12h, window_start_ms=w_start, window_end_ms=w_end)
    assert res_12h_over["valid"] is False
    assert "continuous_outage_limit_exceeded" in res_12h_over["failure_reasons"]

    # 2. Two separate 12h outages = exact 24h total passes; 24h + 1m fails.
    exact_24h = [
        OutageRecord(
            outage_id="g-a",
            start_ms=w_start + hour,
            end_ms=w_start + 13 * hour,
            inst_ids=("BTC-USDT-SWAP", "ETH-USDT-SWAP"),
            activity="trading",
            source=OKX_NOTICE,
        ),
        OutageRecord(
            outage_id="g-b",
            start_ms=w_start + 48 * hour,
            end_ms=w_start + 60 * hour,
            inst_ids=("BTC-USDT-SWAP", "ETH-USDT-SWAP"),
            activity="trading",
            source=OKX_NOTICE,
        ),
    ]
    res_24h = evaluate_outages(outages=exact_24h, window_start_ms=w_start, window_end_ms=w_end)
    assert res_24h["valid"] is True
    assert res_24h["total_outage_minutes"] == 1440
    assert res_24h["longest_continuous_minutes"] == 720

    over_24h = exact_24h + [
        OutageRecord(
            outage_id="g-c",
            start_ms=w_start + 96 * hour,
            end_ms=w_start + 96 * hour + minute,
            inst_ids=("BTC-USDT-SWAP",),
            activity="trading",
            source=OKX_NOTICE,
        )
    ]
    res_24h_over = evaluate_outages(outages=over_24h, window_start_ms=w_start, window_end_ms=w_end)
    assert res_24h_over["valid"] is False
    assert "total_outage_limit_exceeded" in res_24h_over["failure_reasons"]


def test_shared_outages_count_once_and_single_swap_outage_does_not_mask_other_swap():
    w_start = utc_ms("2022-12-18T00:00:00+00:00")
    w_end = utc_ms("2022-12-19T00:00:00+00:00")

    # Default Dec 18, 2022 outage list has BTC [08:40Z, 18:50Z) (610m) and ETH [08:39Z, 18:50Z) (611m).
    res_shared = evaluate_outages(outages=DEFAULT_OUTAGES, window_start_ms=w_start, window_end_ms=w_end)
    assert res_shared["valid"] is True
    # Merged union counts simultaneous BTC/ETH downtime once: 611 minutes (10h11m), masking 11 hourly bars/swap.
    assert res_shared["total_outage_minutes"] == 611
    assert res_shared["longest_continuous_minutes"] == 611
    assert res_shared["instruments"]["BTC-USDT-SWAP"]["masked_hour_count"] == 11
    assert res_shared["instruments"]["ETH-USDT-SWAP"]["masked_hour_count"] == 11
    assert res_shared["outage_list_canonical_sha256"] == outage_list_canonical_digest(DEFAULT_OUTAGES)
    assert len(res_shared["outage_list_canonical_sha256"]) == 64

    # Single-swap outage on BTC only must NOT excuse a missing minute/hour on ETH!
    btc_only = [
        OutageRecord(
            outage_id="btc-only",
            start_ms=utc_ms("2022-12-18T10:00:00+00:00"),
            end_ms=utc_ms("2022-12-18T11:00:00+00:00"),
            inst_ids=("BTC-USDT-SWAP",),
            activity="trading",
            source=OKX_NOTICE,
        )
    ]
    res_one_swap = evaluate_outages(
        outages=btc_only,
        window_start_ms=w_start,
        window_end_ms=w_end,
        required_minute_gaps={
            "ETH-USDT-SWAP": [(utc_ms("2022-12-18T10:15:00+00:00"), utc_ms("2022-12-18T10:16:00+00:00"))]
        },
    )
    assert res_one_swap["instruments"]["BTC-USDT-SWAP"]["masked_hour_count"] == 1
    assert res_one_swap["instruments"]["ETH-USDT-SWAP"]["masked_hour_count"] == 0
    assert res_one_swap["valid"] is False
    assert "uncovered_required_minute_gaps" in res_one_swap["failure_reasons"]


def test_hourly_mask_cannot_excuse_unlisted_minute_in_same_masked_hour():
    w_start = utc_ms("2024-05-01T00:00:00+00:00")
    w_end = utc_ms("2024-05-01T04:00:00+00:00")
    # Outage covers [01:40Z, 02:00Z), which masks the entire 01:00Z hour.
    outages = [
        OutageRecord(
            outage_id="partial-hour-outage",
            start_ms=utc_ms("2024-05-01T01:40:00+00:00"),
            end_ms=utc_ms("2024-05-01T02:00:00+00:00"),
            inst_ids=("BTC-USDT-SWAP",),
            activity="trading",
            source=OKX_NOTICE,
        )
    ]
    # Case A: required minute gap is [01:45Z, 01:50Z) inside the listed outage -> covered, passes.
    covered = evaluate_outages(
        outages=outages,
        window_start_ms=w_start,
        window_end_ms=w_end,
        required_minute_gaps={
            "BTC-USDT-SWAP": [(utc_ms("2024-05-01T01:45:00+00:00"), utc_ms("2024-05-01T01:50:00+00:00"))]
        },
    )
    assert covered["valid"] is True
    assert covered["instruments"]["BTC-USDT-SWAP"]["masked_hours_ms"] == [utc_ms("2024-05-01T01:00:00+00:00")]

    # Case B: unlisted minute [01:10Z, 01:11Z) in that SAME already-masked 01:00Z hour -> MUST FAIL!
    uncovered_same_hour = evaluate_outages(
        outages=outages,
        window_start_ms=w_start,
        window_end_ms=w_end,
        required_minute_gaps={
            "BTC-USDT-SWAP": [(utc_ms("2024-05-01T01:10:00+00:00"), utc_ms("2024-05-01T01:11:00+00:00"))]
        },
    )
    assert uncovered_same_hour["valid"] is False
    assert uncovered_same_hour["instruments"]["BTC-USDT-SWAP"]["uncovered_minute_gaps_ms"] == [
        [utc_ms("2024-05-01T01:10:00+00:00"), utc_ms("2024-05-01T01:11:00+00:00")]
    ]


def test_trading_downtime_does_not_waive_funding_settlement_and_preserves_observed_funding():
    w_start = utc_ms("2022-12-18T00:00:00+00:00")
    w_end = utc_ms("2022-12-19T00:00:00+00:00")
    t_16 = utc_ms("2022-12-18T16:00:00+00:00")
    t_1854 = utc_ms("2022-12-18T18:54:00+00:00")

    # Trading outage alone does NOT excuse a missing funding settlement at 16:00Z!
    missing_funding = evaluate_outages(
        outages=DEFAULT_OUTAGES,
        window_start_ms=w_start,
        window_end_ms=w_end,
        missing_funding_settlements={"BTC-USDT-SWAP": [t_16]},
    )
    assert missing_funding["valid"] is False
    assert missing_funding["instruments"]["BTC-USDT-SWAP"]["unwaived_missing_funding_ms"] == [t_16]

    # When observed (e.g. settled at 18:54Z or during trading halt), funding cash flow is preserved!
    observed_funding = evaluate_outages(
        outages=DEFAULT_OUTAGES,
        window_start_ms=w_start,
        window_end_ms=w_end,
        observed_funding_settlements={"BTC-USDT-SWAP": [t_1854]},
    )
    assert observed_funding["valid"] is True
    assert observed_funding["instruments"]["BTC-USDT-SWAP"]["preserved_funding_settlements_ms"] == [t_1854]


def test_consumer_fixture_nulls_pre_halt_0700_label_and_post_halt_lookbacks_distinct_from_no_trade():
    w_start = utc_ms("2022-12-18T05:00:00+00:00")
    w_end = utc_ms("2022-12-18T22:00:00+00:00")
    evaluated = evaluate_outages(outages=DEFAULT_OUTAGES, window_start_ms=w_start, window_end_ms=w_end)
    masked = set(evaluated["instruments"]["BTC-USDT-SWAP"]["masked_hours_ms"])

    fee_band = Decimal("0.0010")  # 10 bps round-trip fee band

    # 1. 06:00Z bar (lookback=2 needs 05:00, 06:00; forward 1h label uses 07:00) with tiny return 0.0004 <= fee_band:
    #    Valid bar -> classified as "no_trade" (NOT null!).
    h_06 = utc_ms("2022-12-18T06:00:00+00:00")
    c_06 = classify_hourly_row_for_consumer(
        hour_open_ms=h_06,
        masked_hours_ms=masked,
        lookback_hours=2,
        label_horizon_hours=1,
        next_return=Decimal("0.0004"),
        round_trip_fee_band=fee_band,
    )
    assert c_06["features_null"] is False
    assert c_06["label_null"] is False
    assert c_06["label"] == "no_trade"

    # 2. 07:00Z bar right before the 08:39Z halt: features (06:00, 07:00) are valid,
    #    but next-hour label enters masked 08:00Z hour -> label MUST be None (null), NEVER "no_trade"!
    h_07 = utc_ms("2022-12-18T07:00:00+00:00")
    c_07 = classify_hourly_row_for_consumer(
        hour_open_ms=h_07,
        masked_hours_ms=masked,
        lookback_hours=2,
        label_horizon_hours=1,
        next_return=Decimal("0.0000"),
        round_trip_fee_band=fee_band,
    )
    assert c_07["features_null"] is False
    assert c_07["label_null"] is True
    assert c_07["label"] is None

    # 3. 12:00Z bar inside the halt -> both features and label are null.
    h_12 = utc_ms("2022-12-18T12:00:00+00:00")
    c_12 = classify_hourly_row_for_consumer(
        hour_open_ms=h_12,
        masked_hours_ms=masked,
        lookback_hours=2,
        label_horizon_hours=1,
        next_return=Decimal("0.0000"),
        round_trip_fee_band=fee_band,
    )
    assert c_12["bar_masked"] is True
    assert c_12["features_null"] is True
    assert c_12["label_null"] is True
    assert c_12["label"] is None

    # 4. 19:00Z bar right after the halt (lookback=2 needs 18:00Z which is masked; forward label uses 20:00Z unmasked):
    #    features_null is True while label_null is False!
    h_19 = utc_ms("2022-12-18T19:00:00+00:00")
    c_19 = classify_hourly_row_for_consumer(
        hour_open_ms=h_19,
        masked_hours_ms=masked,
        lookback_hours=2,
        label_horizon_hours=1,
        next_return=Decimal("0.0025"),
        round_trip_fee_band=fee_band,
    )
    assert c_19["bar_masked"] is False
    assert c_19["features_null"] is True
    assert c_19["label_null"] is False
    assert c_19["label"] == "long"


def test_outage_record_requires_official_okx_evidence_and_minute_grid():
    with pytest.raises(ValueError):
        evaluate_outages(
            outages=[
                OutageRecord(
                    outage_id="bad-source",
                    start_ms=utc_ms("2024-01-01T00:00:00+00:00"),
                    end_ms=utc_ms("2024-01-01T01:00:00+00:00"),
                    inst_ids=("BTC-USDT-SWAP",),
                    activity="trading",
                    source="https://twitter.com/some_rumor",
                )
            ],
            window_start_ms=utc_ms("2024-01-01T00:00:00+00:00"),
            window_end_ms=utc_ms("2024-01-02T00:00:00+00:00"),
        )
