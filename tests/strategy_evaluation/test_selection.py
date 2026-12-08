"""Synthetic fixture tests for DM6.4 15-candidate net-PF selection, tie-breaks, eligibility, and CLI."""

from datetime import UTC, datetime
from decimal import Decimal
from fractions import Fraction

import pytest

from okx_lab.direction_model.__main__ import DM7_STRATEGY_SPEC_COMMIT, STRATEGY_SPEC_COMMIT
from okx_lab.direction_model.inputs import APPROVED_DATASETS, APPROVED_DATASETS_V2
from okx_lab.signal_dataset.inputs import HOUR, INSTRUMENTS
from okx_lab.strategy_evaluation.__main__ import build_parser, resolve_round_paths
from okx_lab.strategy_evaluation.engine import (
    CandleBar,
    DecisionRow,
    build_development_market_data,
)
from okx_lab.strategy_evaluation.selection import (
    APPROVED_PREDICTION_ARTIFACTS,
    APPROVED_PREDICTION_ARTIFACTS_V2,
    CANDIDATE_HORIZONS,
    CANDIDATE_TAUS,
    MIN_TRADES_PER_SWAP,
    STAGE1_ELIGIBLE_AWAITING_HOLDOUT_VERDICT,
    STAGE1_TERMINAL_FAIL_VERDICT,
    evaluate_development_grid,
    load_development_decisions_for_horizon,
    load_development_market_from_snapshot,
    verify_market_slice_facts,
    verify_price_invariant_against_datasets,
    verify_provisional_decision_reproduction,
)


def _build_grid_fixture(
    *,
    hours_count: int,
    price_step_fn,
    probs_by_horizon,
):
    """Build a synthetic development market and 3-horizon decision set."""
    start = datetime(2024, 3, 1, 0, tzinfo=UTC)
    candles = []
    for inst in INSTRUMENTS:
        price = Decimal("1000")
        candles.append(CandleBar(inst, start - HOUR, start, price))
        for step in range(hours_count):
            price = price_step_fn(inst, step, price)
            candles.append(CandleBar(inst, start + step * HOUR, start + (step + 1) * HOUR, price))

    phase_end = start + hours_count * HOUR
    market = build_development_market_data(
        candles, [], phase_start_utc=start, phase_end_utc=phase_end
    )
    decisions_by_horizon = {}
    for horizon in CANDIDATE_HORIZONS:
        per_inst = {}
        for inst in INSTRUMENTS:
            rows = []
            for step in range(hours_count):
                decision_utc = start + step * HOUR
                fold_start = datetime(decision_utc.year, decision_utc.month, 1, tzinfo=UTC)
                probs = probs_by_horizon(horizon, inst, step)
                rows.append(
                    DecisionRow(
                        inst_id=inst,
                        bar_open_utc=decision_utc - HOUR,
                        decision_utc=decision_utc,
                        fold_start_utc=fold_start,
                        p_short=probs[0],
                        p_no_trade=probs[1],
                        p_long=probs[2],
                        available=True,
                    )
                )
            per_inst[inst] = tuple(rows)
        decisions_by_horizon[horizon] = per_inst
    fold_starts = sorted(
        {
            datetime((start + s * HOUR).year, (start + s * HOUR).month, 1, tzinfo=UTC)
            for s in range(hours_count)
        }
    )
    return decisions_by_horizon, market, fold_starts


def test_15_candidate_grid_count_and_inconclusive_under_200_trades():
    # Point 8a: 15 candidates (3 horizons x 5 taus); < 200 non-overlapping trades -> INCONCLUSIVE.
    assert CANDIDATE_HORIZONS == (1, 4, 8)
    assert CANDIDATE_TAUS == (0.40, 0.45, 0.50, 0.55, 0.60)
    assert MIN_TRADES_PER_SWAP == 200
    assert set(APPROVED_PREDICTION_ARTIFACTS) == {1, 4, 8}

    decisions, market, folds = _build_grid_fixture(
        hours_count=50,  # at most 50 trades < 200 minimum
        price_step_fn=lambda _inst, _step, p: p + Decimal("5"),
        probs_by_horizon=lambda _h, _inst, _s: (0.05, 0.05, 0.90),
    )
    result = evaluate_development_grid(
        decisions, market, fold_starts=folds, seeds=(202612070000, 202612070001)
    )
    assert result["candidate_count"] == 15
    assert result["horizon_configurations_attempted"] == 3
    assert len(result["candidates"]) == 15
    assert all("combined" in c["coin_flip"] for c in result["candidates"])
    assert all(not c["qualifies"] for c in result["candidates"])
    assert result["selection_status"] == "INCONCLUSIVE"
    assert result["eligibility_status"] == "INCONCLUSIVE"
    assert result["selected_horizon_hours"] is None
    assert result["selected_tau"] is None


def test_tie_break_selects_higher_tau_then_longer_horizon_with_200_trade_floor():
    # Point 8b: Use 1,700 hours so even 8h achieves 212 >= 200 non-overlapping trades on BOTH swaps!
    # Oscillating prices (+1% on even steps, -1% on odd steps) keep buy-and-hold near 0 bp while a
    # directional strategy predicting the exact oscillation wins strongly.
    def oscillating_price(_inst: str, step: int, prev: Decimal) -> Decimal:
        # Alternate between 1000 and 1040 (+400 bp then -384.615... bp) every hour;
        # over 8h (even length), we instead alternate every 8 hours so 1h, 4h, 8h can all see moves!
        block = (step // 8) % 2
        # Within each 8h block, step up by +10 per hour on even blocks, down by -10 per hour on odd blocks:
        # Block 0 (steps 0..7): 1000 -> 1080; Block 1 (steps 8..15): 1080 -> 1000!
        return prev + (Decimal("10") if block == 0 else Decimal("-10"))

    # Make 4h and 8h emit probability 0.52 in the true direction on every 8h block start (and losses on
    # every 5th block so PF is finite and identical!), while 1h abstains (p_no_trade=0.80).
    # First test higher-tau tie-break within 4h ONLY (8h abstains): at tau=0.40, 0.45, 0.50,
    # probability 0.52 fires the exact same trades => exact tie broken by highest qualifying tau = 0.50!
    def probs_4h_only(horizon: int, _inst: str, step: int) -> tuple[float, float, float]:
        if horizon != 4 or step % 4 != 0:
            return (0.10, 0.80, 0.10)
        block = (step // 8) % 2
        win_dir = block == 0
        # Flip every 5th trade into a loss so net_pf is finite (> 1.2)
        if (step // 4) % 5 == 4:
            win_dir = not win_dir
        return (0.10, 0.38, 0.52) if win_dir else (0.52, 0.38, 0.10)

    decisions, market, folds = _build_grid_fixture(
        hours_count=1700,
        price_step_fn=oscillating_price,
        probs_by_horizon=probs_4h_only,
    )
    res_tau_tie = evaluate_development_grid(decisions, market, fold_starts=folds)
    assert res_tau_tie["selection_status"] == "SELECTED"
    assert res_tau_tie["selected_horizon_hours"] == 4
    assert res_tau_tie["selected_tau"] == 0.50
    assert res_tau_tie["eligibility_status"] == "ELIGIBLE"

    # Now construct an EXACT rational unweighted-mean PF tie between (H=4, tau=0.50) and (H=8, tau=0.50):
    # Over 200 cycles of 16h (3,200 hours):
    # - Entry at 16*k uses bar (16*k - 1), whose close is 1000.
    # - 4h exit at (16*k + 4) uses bar (16*k + 3), whose close is 1030 (+300 bp).
    # - 8h exit at (16*k + 8) uses bar (16*k + 7), whose close is ALSO 1030 (+300 bp).
    # - Bars (16*k + 12)..(16*k + 15) reset close back to 1000 before the next entry at 16*(k + 1).
    start = datetime(2024, 3, 1, 0, tzinfo=UTC)
    total_hours = 3200
    candles = []
    for inst in INSTRUMENTS:
        candles.append(CandleBar(inst, start - HOUR, start, Decimal("1000")))
        for step in range(total_hours):
            p = Decimal("1030") if (step % 16) < 12 else Decimal("1000")
            candles.append(CandleBar(inst, start + step * HOUR, start + (step + 1) * HOUR, p))

    tie_market = build_development_market_data(
        candles, [], phase_start_utc=start, phase_end_utc=start + total_hours * HOUR
    )
    tie_decisions = {}
    for horizon in CANDIDATE_HORIZONS:
        per_inst = {}
        for inst in INSTRUMENTS:
            rows = []
            for step in range(total_hours):
                dt = start + step * HOUR
                fold = datetime(dt.year, dt.month, 1, tzinfo=UTC)
                if horizon in (4, 8) and step % 16 == 0 and (step // 16) < 200:
                    # 160 wins (+300 - 14 = +286 bp), 40 losses (-300 - 14 = -314 bp) -> exact PF tie!
                    is_win = (step // 16) % 5 != 4
                    probs = (0.10, 0.38, 0.52) if is_win else (0.52, 0.38, 0.10)
                else:
                    probs = (0.10, 0.80, 0.10)
                rows.append(DecisionRow(inst, dt - HOUR, dt, fold, *probs, True))
            per_inst[inst] = tuple(rows)
        tie_decisions[horizon] = per_inst

    tie_folds = sorted(
        {datetime((start + s * HOUR).year, (start + s * HOUR).month, 1, tzinfo=UTC) for s in range(total_hours)}
    )
    res_h_tie = evaluate_development_grid(
        tie_decisions, tie_market, fold_starts=tie_folds, seeds=(202612070000, 202612070001)
    )
    c_4h = next(c for c in res_h_tie["candidates"] if (c["horizon_hours"], c["tau"]) == (4, 0.50))
    c_8h = next(c for c in res_h_tie["candidates"] if (c["horizon_hours"], c["tau"]) == (8, 0.50))
    assert c_4h["unweighted_mean_swap_net_pf"] == c_8h["unweighted_mean_swap_net_pf"]
    assert res_h_tie["selection_status"] == "SELECTED"
    assert res_h_tie["selected_tau"] == 0.50
    assert res_h_tie["selected_horizon_hours"] == 8  # Tie at tau=0.50 broken by longer H (8h > 4h)!


def test_eligibility_records_dm6_round_fail_when_any_gate_fails_on_either_swap():
    # Point 8c: Qualifying candidate (>= 200 trades/swap) that wins on BTC (PF > 1.2)
    # but has PF < 1.2 on ETH must record selection_status == "SELECTED" and eligibility_status == "DM6_ROUND_FAIL".
    def flat_or_step(_inst: str, step: int, _prev: Decimal) -> Decimal:
        return Decimal("1030") if step % 2 == 0 else Decimal("1000")

    def asymmetric_probs(horizon: int, inst: str, step: int) -> tuple[float, float, float]:
        if horizon != 1 or step >= 220:
            return (0.10, 0.80, 0.10)
        up_next = step % 2 == 0
        if inst == "BTC-USDT-SWAP":
            want_long = up_next  # 100% wins on BTC
        else:
            # 50% wins on ETH -> PF ~ 286 / 314 < 1.0 < 1.2 -> fails ETH PF gate!
            want_long = up_next if (step % 2 == 0 and (step // 2) % 2 == 0) or (step % 2 == 1 and (step // 2) % 2 == 1) else not up_next
        return (0.10, 0.35, 0.55) if want_long else (0.55, 0.35, 0.10)

    decisions, market, folds = _build_grid_fixture(
        hours_count=230,
        price_step_fn=flat_or_step,
        probs_by_horizon=asymmetric_probs,
    )
    result = evaluate_development_grid(decisions, market, fold_starts=folds)
    assert result["selection_status"] == "SELECTED"
    assert result["selected_horizon_hours"] == 1
    assert result["selected_tau"] == 0.55
    assert result["eligibility_status"] == "DM6_ROUND_FAIL"


def test_progress_lines_are_ascii_and_carry_no_pnl_values():
    lines = []
    decisions, market, folds = _build_grid_fixture(
        hours_count=20,
        price_step_fn=lambda _inst, _step, p: p + Decimal("5"),
        probs_by_horizon=lambda _h, _inst, _s: (0.05, 0.05, 0.90),
    )
    from okx_lab.strategy_evaluation.selection import evaluate_development_grid_with_trades

    evaluate_development_grid_with_trades(
        decisions, market, fold_starts=folds, seeds=(202612070000,), progress=lines.append
    )
    assert len(lines) == 15
    for line in lines:
        assert line.isascii()
        assert line.startswith("candidate H=") and "tau=" in line and "elapsed_s=" in line
        assert "bp" not in line and "pf" not in line.lower()
    assert {line.split()[1] for line in lines} == {"H=1", "H=4", "H=8"}


def test_cli_exposes_evaluate_development_only_and_no_score_holdout():
    parser = build_parser()
    parsed = parser.parse_args([
        "evaluate-development",
        "--snapshot", "data/okx/snapshots/stage-0-first",
        "--output", "runs/stage-1/strategy-evaluation-dm6-development.json",
    ])
    assert parsed.command == "evaluate-development"
    with pytest.raises(SystemExit):
        parser.parse_args(["score-holdout"])


def test_loaders_reject_holdout_paths_and_slice_synthetic_snapshot_at_wall(tmp_path):
    import hashlib
    import json
    import pyarrow as pa
    import pyarrow.parquet as pq
    from okx_lab.direction_model.run import DEV_SCHEMA, HOLDOUT_SCHEMA
    from okx_lab.market_data.snapshot import (
        CANDLES_PARQUET_SCHEMA,
        FUNDING_PARQUET_SCHEMA,
        canonical_json_sha256,
    )
    from okx_lab.signal_dataset.dataset import SCHEMA as DATASET_SCHEMA
    from okx_lab.signal_dataset.features import FEATURE_ALLOWLIST
    from okx_lab.strategy_evaluation.engine import DEV_PHASE_END, DEV_PHASE_START

    # 1) Direct holdout path or .parquet file is refused immediately
    with pytest.raises(ValueError, match="refuses"):
        load_development_decisions_for_horizon(
            tmp_path / "ds", tmp_path / "holdout.parquet", horizon_hours=1, verify_pinned_hashes=False
        )
    with pytest.raises(ValueError, match="refuses"):
        load_development_decisions_for_horizon(
            tmp_path / "ds", tmp_path / "holdout-dir", horizon_hours=1, verify_pinned_hashes=False
        )

    # 2) Build a synthetic Stage 0 snapshot containing BOTH pre-wall and holdout candles/funding
    snap = tmp_path / "stage-0-first"
    (snap / "series").mkdir(parents=True)
    (snap / "evidence").mkdir(parents=True)

    candle_rows = []
    funding_rows = []
    for inst in INSTRUMENTS:
        for stamp in (DEV_PHASE_START - HOUR, DEV_PHASE_END - HOUR, DEV_PHASE_END, DEV_PHASE_END + HOUR):
            candle_rows.append({
                "inst_id": inst,
                "open_time": stamp,
                "close_time": stamp + HOUR,
                "open": Decimal("1000"),
                "high": Decimal("1010"),
                "low": Decimal("990"),
                "close": Decimal("1005") if stamp < DEV_PHASE_END else Decimal("99999"),
                "volume_contracts": Decimal("10"),
                "is_masked": False,
                "overlap_verified": True,
                "primary_origin": "rest",
                "source_refs": ["fixture"],
                "schema_version": 1,
            })
        for f_stamp, rate in (
            (DEV_PHASE_END - HOUR, Decimal("0.0001")),
            (DEV_PHASE_END, Decimal("0.0002")),
            (DEV_PHASE_END + 8 * HOUR, Decimal("0.9999")),  # holdout funding -> must be sliced out!
        ):
            funding_rows.append({
                "inst_id": inst,
                "scheduled_time": f_stamp,
                "settlement_time": f_stamp,
                "realized_rate": rate,
                "overlap_verified": True,
                "primary_origin": "rest",
                "schedule_exception_source": None,
                "source_refs": ["fixture"],
                "schema_version": 1,
            })

    candles_path = snap / "series" / "candles.parquet"
    pq.write_table(pa.Table.from_pylist(candle_rows, schema=CANDLES_PARQUET_SCHEMA), candles_path)
    funding_path = snap / "series" / "funding.parquet"
    pq.write_table(pa.Table.from_pylist(funding_rows, schema=FUNDING_PARQUET_SCHEMA), funding_path)

    outages_doc = {"outages": [], "schema_version": 1}
    outages_bytes = json.dumps(outages_doc).encode()
    outages_path = snap / "evidence" / "outages.json"
    outages_path.write_bytes(outages_bytes)
    outages_canon = canonical_json_sha256(outages_doc)

    mask_doc = {
        "masked_hours_utc": {inst: [] for inst in INSTRUMENTS},
        "outage_list_canonical_sha256": outages_canon,
        "outages_file_sha256": hashlib.sha256(outages_bytes).hexdigest(),
    }
    mask_bytes = json.dumps(mask_doc).encode()
    mask_path = snap / "evidence" / "hourly_mask.json"
    mask_path.write_bytes(mask_bytes)

    snap_manifest = {
        "snapshot_id": "stage-0-first",
        "digests": {"outage_list_canonical_sha256": outages_canon},
        "series": {
            "candles": {"path": "series/candles.parquet", "file_sha256": hashlib.sha256(candles_path.read_bytes()).hexdigest()},
            "funding": {"path": "series/funding.parquet", "file_sha256": hashlib.sha256(funding_path.read_bytes()).hexdigest()},
        },
        "evidence": {
            "hourly_mask": {"path": "evidence/hourly_mask.json", "file_sha256": hashlib.sha256(mask_bytes).hexdigest()},
            "outages": {"path": "evidence/outages.json", "file_sha256": hashlib.sha256(outages_bytes).hexdigest()},
        },
    }
    (snap / "manifest.json").write_bytes(json.dumps(snap_manifest).encode())

    market, _ = load_development_market_from_snapshot(snap, verify_pinned_manifest=False)
    for inst in INSTRUMENTS:
        assert [b.open_time for b in market.candles_for(inst)] == [DEV_PHASE_START - HOUR, DEV_PHASE_END - HOUR]
        assert [e.settlement_time for e in market.funding_for(inst)] == [DEV_PHASE_END - HOUR, DEV_PHASE_END]

    # 3) Verify load_development_decisions_for_horizon never reads label/forward_return and rejects holdout timestamps
    ds_dir = tmp_path / "ds-4h"
    ds_dir.mkdir()
    ds_rows = [
        {
            **dict.fromkeys(FEATURE_ALLOWLIST, 0.1),
            "inst_id": inst,
            "bar_open_utc": DEV_PHASE_START - HOUR,
            "decision_utc": DEV_PHASE_START,
            "label_end_utc": DEV_PHASE_START + 4 * HOUR,
            "label_status": "valid",
            "label": "short",
            "forward_return": -0.99,
        }
        for inst in INSTRUMENTS
    ]
    ds_pq = ds_dir / "dataset.parquet"
    pq.write_table(pa.Table.from_pylist(ds_rows, schema=DATASET_SCHEMA), ds_pq)
    ds_sha = hashlib.sha256(ds_pq.read_bytes()).hexdigest()
    (ds_dir / "manifest.json").write_bytes(
        json.dumps({"horizon_hours": 4, "dataset_file_sha256": ds_sha}).encode()
    )

    pred_dir = tmp_path / "pred-4h"
    pred_dir.mkdir()
    dev_pred_rows = [
        {
            "inst_id": inst,
            "bar_open_utc": DEV_PHASE_START - HOUR,
            "decision_utc": DEV_PHASE_START,
            "label_end_utc": DEV_PHASE_START + 4 * HOUR,
            "fold_start_utc": DEV_PHASE_START,
            "p_short": 0.1,
            "p_no_trade": 0.2,
            "p_long": 0.7,
            "decision": "long",
            "abstention_reason": None,
            "label": "short",
            "label_status": "valid",
            "forward_return": -0.99,
        }
        for inst in INSTRUMENTS
    ]
    dev_pq = pred_dir / "development.parquet"
    ho_pq = pred_dir / "holdout.parquet"
    pq.write_table(pa.Table.from_pylist(dev_pred_rows, schema=DEV_SCHEMA), dev_pq)
    pq.write_table(pa.Table.from_pylist([], schema=HOLDOUT_SCHEMA), ho_pq)
    dev_sha = hashlib.sha256(dev_pq.read_bytes()).hexdigest()
    ho_sha = hashlib.sha256(ho_pq.read_bytes()).hexdigest()
    (pred_dir / "manifest.json").write_bytes(
        json.dumps({
            "horizon_hours": 4,
            "prediction_files": {
                "development": {"file_sha256": dev_sha},
                "holdout": {"file_sha256": ho_sha},
            },
        }).encode()
    )
    loaded_rows, _ = load_development_decisions_for_horizon(
        ds_dir, pred_dir, horizon_hours=4, verify_pinned_hashes=False
    )
    for inst in INSTRUMENTS:
        assert len(loaded_rows[inst]) == 1
        assert not hasattr(loaded_rows[inst][0], "label")
        assert not hasattr(loaded_rows[inst][0], "forward_return")


def test_preflight_checks_decision_reproduction_price_invariant_and_market_facts(tmp_path):
    import hashlib
    import json
    import pyarrow as pa
    import pyarrow.parquet as pq
    from okx_lab.direction_model.run import DEV_SCHEMA, HOLDOUT_SCHEMA
    from okx_lab.signal_dataset.dataset import SCHEMA as DATASET_SCHEMA
    from okx_lab.signal_dataset.features import FEATURE_ALLOWLIST
    from okx_lab.strategy_evaluation.engine import (
        DEV_PHASE_END,
        DEV_PHASE_START,
        FundingEvent,
        simulate_candidate,
    )

    # 8-hour synthetic window ending at DEV_PHASE_END so all of 1h, 4h, 8h can execute a trade
    phase_start = DEV_PHASE_END - 8 * HOUR
    candles = []
    funding = []
    for inst in INSTRUMENTS:
        for i in range(9):  # opens from phase_start - 1h .. phase_end - 1h
            price = Decimal("1000") + Decimal(10 * i)
            candles.append(CandleBar(inst, phase_start + (i - 1) * HOUR, phase_start + i * HOUR, price))
        funding.append(FundingEvent(inst, DEV_PHASE_END, Decimal("0.0002")))
    market = build_development_market_data(
        candles, funding, phase_start_utc=phase_start, phase_end_utc=DEV_PHASE_END
    )

    # Market slice facts pass with expected counts (0 masked, 1 settlement including wall)
    facts = verify_market_slice_facts(
        market, expected_masked_hours=0, expected_settlements=1, require_wall_settlement=True
    )
    assert facts["passed"] is True
    with pytest.raises(ValueError, match="settlement"):
        verify_market_slice_facts(
            market, expected_masked_hours=0, expected_settlements=1647, require_wall_settlement=True
        )

    dataset_dirs = {}
    prediction_dirs = {}
    decisions_by_h = {}
    trades_by_h = {}
    closes_by_open = {
        (b.inst_id, b.open_time): b.close for inst in INSTRUMENTS for b in market.candles_for(inst)
    }

    for h in CANDIDATE_HORIZONS:
        ds_dir = tmp_path / f"ds-{h}h"
        pr_dir = tmp_path / f"pr-{h}h"
        ds_dir.mkdir()
        pr_dir.mkdir()
        ds_rows = []
        pr_rows = []
        for inst in INSTRUMENTS:
            dt = phase_start
            entry_c = closes_by_open[(inst, dt - HOUR)]
            exit_c = closes_by_open[(inst, dt - HOUR + h * HOUR)]
            fwd = float((exit_c - entry_c) / entry_c)
            ds_rows.append({
                **dict.fromkeys(FEATURE_ALLOWLIST, 0.01),
                "inst_id": inst,
                "bar_open_utc": dt - HOUR,
                "decision_utc": dt,
                "label_end_utc": dt + h * HOUR,
                "label_status": "valid",
                "label": "long",
                "forward_return": fwd,
            })
            pr_rows.append({
                "inst_id": inst,
                "bar_open_utc": dt - HOUR,
                "decision_utc": dt,
                "label_end_utc": dt + h * HOUR,
                "fold_start_utc": datetime(dt.year, dt.month, 1, tzinfo=UTC),
                "p_short": 0.10,
                "p_no_trade": 0.20,
                "p_long": 0.70,
                "decision": "long",
                "abstention_reason": None,
                "label": "long",
                "label_status": "valid",
                "forward_return": fwd,
            })
        ds_pq = ds_dir / "dataset.parquet"
        pq.write_table(pa.Table.from_pylist(ds_rows, schema=DATASET_SCHEMA), ds_pq)
        (ds_dir / "manifest.json").write_bytes(
            json.dumps({"horizon_hours": h, "dataset_file_sha256": hashlib.sha256(ds_pq.read_bytes()).hexdigest()}).encode()
        )
        dev_pq = pr_dir / "development.parquet"
        ho_pq = pr_dir / "holdout.parquet"
        pq.write_table(pa.Table.from_pylist(pr_rows, schema=DEV_SCHEMA), dev_pq)
        pq.write_table(pa.Table.from_pylist([], schema=HOLDOUT_SCHEMA), ho_pq)
        (pr_dir / "manifest.json").write_bytes(
            json.dumps({
                "horizon_hours": h,
                "prediction_files": {
                    "development": {"file_sha256": hashlib.sha256(dev_pq.read_bytes()).hexdigest()},
                    "holdout": {"file_sha256": hashlib.sha256(ho_pq.read_bytes()).hexdigest()},
                },
            }).encode()
        )
        dataset_dirs[h] = ds_dir
        prediction_dirs[h] = pr_dir
        loaded, _ = load_development_decisions_for_horizon(
            ds_dir, pr_dir, horizon_hours=h, verify_pinned_hashes=False
        )
        decisions_by_h[h] = loaded
        sims = simulate_candidate(loaded, market, horizon_hours=h, tau=0.45)
        trades_by_h[h] = [t for inst in INSTRUMENTS for t in sims[inst].trades]

    dec_check = verify_provisional_decision_reproduction(decisions_by_h, prediction_dirs)
    assert dec_check["passed"] is True
    assert all(dec_check["horizons"][str(h)]["rows_checked"] == 2 for h in CANDIDATE_HORIZONS)

    price_check = verify_price_invariant_against_datasets(trades_by_h, dataset_dirs)
    assert price_check["passed"] is True
    assert price_check["total_trades_checked"] == 6

    # Corrupt exported decision -> must raise
    bad_rows = pq.read_table(prediction_dirs[4] / "development.parquet").to_pylist()
    bad_rows[0]["decision"] = "abstain"
    bad_rows[0]["abstention_reason"] = "below_threshold"
    pq.write_table(pa.Table.from_pylist(bad_rows, schema=DEV_SCHEMA), prediction_dirs[4] / "development.parquet")
    with pytest.raises(ValueError, match="Decision reproduction mismatch"):
        verify_provisional_decision_reproduction(decisions_by_h, prediction_dirs)

    # Corrupt dataset forward_return -> must raise
    bad_ds = pq.read_table(dataset_dirs[4] / "dataset.parquet").to_pylist()
    bad_ds[0]["forward_return"] = -0.12345
    pq.write_table(pa.Table.from_pylist(bad_ds, schema=DATASET_SCHEMA), dataset_dirs[4] / "dataset.parquet")
    with pytest.raises(ValueError, match="Price invariant mismatch"):
        verify_price_invariant_against_datasets(trades_by_h, dataset_dirs)


def test_round3_pinned_v2_registry_cli_resolution_and_tamper_rejection(tmp_path):
    import hashlib
    import json
    import pyarrow as pa
    import pyarrow.parquet as pq
    from okx_lab.direction_model.run import DEV_SCHEMA
    from okx_lab.signal_dataset.dataset import SCHEMA_V2
    from okx_lab.signal_dataset.features import FEATURE_ALLOWLIST_V2
    from okx_lab.strategy_evaluation.engine import DEV_PHASE_START

    # Verify Round 2 pinned registry is preserved alongside Round 3 pinned v2 registry
    assert set(APPROVED_PREDICTION_ARTIFACTS) == {1, 4, 8}
    assert set(APPROVED_PREDICTION_ARTIFACTS_V2) == {1, 4, 8}
    assert APPROVED_PREDICTION_ARTIFACTS_V2[1]["relative_dir"] == "runs/stage-1/direction-model-v2-1h"
    assert APPROVED_PREDICTION_ARTIFACTS_V2[1]["manifest_sha256"] == "74280c9b8dcdcf227cfa226bc6eca78245dabe5af269134caac3eb829df94fb0"
    assert APPROVED_PREDICTION_ARTIFACTS_V2[1]["development_parquet_sha256"] == "fc3adc047e62b4710ac500e2b9c31b288a91a44cddda464db81682922b55459c"
    assert APPROVED_PREDICTION_ARTIFACTS_V2[1]["holdout_parquet_sha256"] == "27f0725f1d2174ace29846f1b0fa17ce32da4b68f4ae1406df82bf172294b543"
    assert APPROVED_PREDICTION_ARTIFACTS_V2[4]["relative_dir"] == "runs/stage-1/direction-model-v2-4h"
    assert APPROVED_PREDICTION_ARTIFACTS_V2[4]["manifest_sha256"] == "dd6e5527763c882016187c953ba555c82eba6ca0a5fa7016e287867c95a0ce80"
    assert APPROVED_PREDICTION_ARTIFACTS_V2[4]["development_parquet_sha256"] == "2b2ffc2a82bc72479dc1b6de84b62160cd98f2965aaca05b6bd546bd48497d98"
    assert APPROVED_PREDICTION_ARTIFACTS_V2[4]["holdout_parquet_sha256"] == "dae60637cda125e063b32fbd554f0a68e2ce8009bc7a4077b794961e665e2966"
    assert APPROVED_PREDICTION_ARTIFACTS_V2[8]["relative_dir"] == "runs/stage-1/direction-model-v2-8h"
    assert APPROVED_PREDICTION_ARTIFACTS_V2[8]["manifest_sha256"] == "8697f42567ac0890b9c5a76e87081faf776b35da13d0aad2ab58144ec4eb7935"
    assert APPROVED_PREDICTION_ARTIFACTS_V2[8]["development_parquet_sha256"] == "3b91632053147eaf1a0dd1bc430295d0adf215e66fac67b33c3f965b6c832294"
    assert APPROVED_PREDICTION_ARTIFACTS_V2[8]["holdout_parquet_sha256"] == "af23b5b2f6dfce6d62f63a039478cd360a69bde5f3791cdf2f79c3e1731ca45c"

    parser = build_parser()
    args_r2 = parser.parse_args(["evaluate-development", "--snapshot", "s", "--output", "o"])
    ds_r2, pr_r2, spec_r2 = resolve_round_paths(args_r2, root=tmp_path)
    assert spec_r2 == STRATEGY_SPEC_COMMIT
    assert ds_r2[1] == (tmp_path / APPROVED_DATASETS[1]["relative_dir"]).resolve()
    assert pr_r2[8] == (tmp_path / APPROVED_PREDICTION_ARTIFACTS[8]["relative_dir"]).resolve()

    args_r3 = parser.parse_args(["evaluate-development", "--round", "3", "--snapshot", "s", "--output", "o"])
    ds_r3, pr_r3, spec_r3 = resolve_round_paths(args_r3, root=tmp_path)
    assert spec_r3 == DM7_STRATEGY_SPEC_COMMIT
    assert ds_r3[1] == (tmp_path / APPROVED_DATASETS_V2[1]["relative_dir"]).resolve()
    assert pr_r3[4] == (tmp_path / APPROVED_PREDICTION_ARTIFACTS_V2[4]["relative_dir"]).resolve()

    args_preflight = parser.parse_args(["preflight", "--round", "3", "--snapshot", "s"])
    assert args_preflight.command == "preflight" and args_preflight.round == 3

    # Cross-round or unapproved directory override in Round 3 must be rejected
    args_cross = parser.parse_args([
        "evaluate-development", "--round", "3", "--snapshot", "s",
        "--predictions-1h", str(tmp_path / "runs/stage-1/direction-model"),
        "--output", "o",
    ])
    with pytest.raises(ValueError, match="Round 3"):
        resolve_round_paths(args_cross, root=tmp_path)

    # Synthetic tampered v2 artifact directory must be rejected when verify_pinned_hashes=True
    ds_dir = tmp_path / "v2-ds-1h"
    pr_dir = tmp_path / "v2-pr-1h"
    ds_dir.mkdir()
    pr_dir.mkdir()
    feat_vals = {name: 0.1 for name in FEATURE_ALLOWLIST_V2}
    feat_vals["hour_of_day_utc"] = 0
    feat_vals["day_of_week_utc"] = 4
    ds_rows = [
        {
            **feat_vals,
            "inst_id": inst,
            "bar_open_utc": DEV_PHASE_START - HOUR,
            "decision_utc": DEV_PHASE_START,
            "label_end_utc": DEV_PHASE_START + HOUR,
            "label_status": "valid",
            "label": "long",
            "forward_return": 0.01,
        }
        for inst in INSTRUMENTS
    ]
    ds_pq = ds_dir / "dataset.parquet"
    pq.write_table(pa.Table.from_pylist(ds_rows, schema=SCHEMA_V2), ds_pq)
    ds_sha = hashlib.sha256(ds_pq.read_bytes()).hexdigest()
    (ds_dir / "manifest.json").write_bytes(
        json.dumps({"schema_version": 2, "horizon_hours": 1, "dataset_file_sha256": ds_sha}).encode()
    )

    pr_rows = [
        {
            "inst_id": inst,
            "bar_open_utc": DEV_PHASE_START - HOUR,
            "decision_utc": DEV_PHASE_START,
            "label_end_utc": DEV_PHASE_START + HOUR,
            "fold_start_utc": DEV_PHASE_START,
            "p_short": 0.1,
            "p_no_trade": 0.2,
            "p_long": 0.7,
            "decision": "long",
            "abstention_reason": None,
            "label": "long",
            "label_status": "valid",
            "forward_return": 0.01,
        }
        for inst in INSTRUMENTS
    ]
    dev_pq = pr_dir / "development.parquet"
    pq.write_table(pa.Table.from_pylist(pr_rows, schema=DEV_SCHEMA), dev_pq)
    dev_sha = hashlib.sha256(dev_pq.read_bytes()).hexdigest()
    (pr_dir / "manifest.json").write_bytes(
        json.dumps({
            "dataset_schema_version": 2,
            "horizon_hours": 1,
            "prediction_files": {
                "development": {"file_sha256": dev_sha},
                "holdout": {"file_sha256": "deadbeef" * 8},
            },
        }).encode()
    )
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        load_development_decisions_for_horizon(
            ds_dir, pr_dir, horizon_hours=1, development_round=3, verify_pinned_hashes=True
        )


def test_round3_verdicts_dm7_round_fail_inconclusive_and_eligible():
    assert STAGE1_TERMINAL_FAIL_VERDICT == "Stage 1 FAIL (development budget 3/3 exhausted)"
    assert "PENDING_OGUZ_HOLDOUT_DECISION" in STAGE1_ELIGIBLE_AWAITING_HOLDOUT_VERDICT

    # 1) INCONCLUSIVE (< 200 trades per swap) -> Stage 1 FAIL (development budget 3/3 exhausted)
    dec_inc, mkt_inc, folds_inc = _build_grid_fixture(
        hours_count=40,
        price_step_fn=lambda _inst, _step, p: p + Decimal("5"),
        probs_by_horizon=lambda _h, _inst, _s: (0.05, 0.05, 0.90),
    )
    res_inc = evaluate_development_grid(
        dec_inc, mkt_inc, fold_starts=folds_inc, development_round=3, seeds=(202612070000,)
    )
    assert res_inc["development_round"] == 3
    assert res_inc["selection_status"] == "INCONCLUSIVE"
    assert res_inc["eligibility_status"] == "INCONCLUSIVE"
    assert res_inc["stage1_terminal_verdict"] == "Stage 1 FAIL (development budget 3/3 exhausted)"

    # 2) Selected candidate failing a gate -> DM7_ROUND_FAIL + Stage 1 FAIL (development budget 3/3 exhausted)
    #    while Round 2 on the exact same inputs continues to return DM6_ROUND_FAIL without stage1_terminal_verdict.
    def flat_or_step(_inst: str, step: int, _prev: Decimal) -> Decimal:
        return Decimal("1030") if step % 2 == 0 else Decimal("1000")

    def asymmetric_probs(horizon: int, inst: str, step: int) -> tuple[float, float, float]:
        if horizon != 1 or step >= 220:
            return (0.10, 0.80, 0.10)
        up_next = step % 2 == 0
        if inst == "BTC-USDT-SWAP":
            want_long = up_next
        else:
            want_long = up_next if (step // 2) % 2 == 0 else not up_next
        return (0.10, 0.35, 0.55) if want_long else (0.55, 0.35, 0.10)

    dec_fail, mkt_fail, folds_fail = _build_grid_fixture(
        hours_count=230,
        price_step_fn=flat_or_step,
        probs_by_horizon=asymmetric_probs,
    )
    res_r2 = evaluate_development_grid(
        dec_fail, mkt_fail, fold_starts=folds_fail, development_round=2, seeds=(202612070000,)
    )
    assert res_r2["development_round"] == 2
    assert res_r2["eligibility_status"] == "DM6_ROUND_FAIL"
    assert "stage1_terminal_verdict" not in res_r2

    res_r3_fail = evaluate_development_grid(
        dec_fail, mkt_fail, fold_starts=folds_fail, development_round=3, seeds=(202612070000,)
    )
    assert res_r3_fail["development_round"] == 3
    assert res_r3_fail["selection_status"] == "SELECTED"
    assert res_r3_fail["eligibility_status"] == "DM7_ROUND_FAIL"
    assert res_r3_fail["stage1_terminal_verdict"] == "Stage 1 FAIL (development budget 3/3 exhausted)"
    assert all("trade_decomposition" in c for c in res_r3_fail["candidates"])

    # 3) ELIGIBLE -> awaits Oguz's holdout decision and does NOT record Stage 1 FAIL
    def oscillating_price(_inst: str, step: int, prev: Decimal) -> Decimal:
        block = (step // 8) % 2
        return prev + (Decimal("10") if block == 0 else Decimal("-10"))

    def winning_probs(horizon: int, _inst: str, step: int) -> tuple[float, float, float]:
        if horizon != 4 or step % 4 != 0:
            return (0.10, 0.80, 0.10)
        win_dir = ((step // 8) % 2) == 0
        if (step // 4) % 5 == 4:
            win_dir = not win_dir
        return (0.10, 0.38, 0.52) if win_dir else (0.52, 0.38, 0.10)

    dec_win, mkt_win, folds_win = _build_grid_fixture(
        hours_count=1700,
        price_step_fn=oscillating_price,
        probs_by_horizon=winning_probs,
    )
    res_r3_win = evaluate_development_grid(dec_win, mkt_win, fold_starts=folds_win, development_round=3)
    assert res_r3_win["development_round"] == 3
    assert res_r3_win["selection_status"] == "SELECTED"
    assert res_r3_win["eligibility_status"] == "ELIGIBLE"
    assert res_r3_win["stage1_terminal_verdict"] == STAGE1_ELIGIBLE_AWAITING_HOLDOUT_VERDICT
    assert "Stage 1 FAIL" not in res_r3_win["stage1_terminal_verdict"]


def test_round3_evaluate_development_never_opens_holdout_predictions_or_claim_ledger(
    tmp_path, monkeypatch
):
    import hashlib
    import json
    from pathlib import Path
    import pyarrow as pa
    import pyarrow.parquet as pq
    from okx_lab.direction_model.run import DEV_SCHEMA
    from okx_lab.signal_dataset.dataset import SCHEMA_V2
    from okx_lab.signal_dataset.features import FEATURE_ALLOWLIST_V2
    from okx_lab.strategy_evaluation.engine import DEV_PHASE_START

    ds_dir = tmp_path / "v2-ds-4h"
    pr_dir = tmp_path / "v2-pr-4h"
    ds_dir.mkdir()
    pr_dir.mkdir()
    feat_vals = {name: 0.2 for name in FEATURE_ALLOWLIST_V2}
    feat_vals["hour_of_day_utc"] = 0
    feat_vals["day_of_week_utc"] = 4
    ds_rows = [
        {
            **feat_vals,
            "inst_id": inst,
            "bar_open_utc": DEV_PHASE_START - HOUR,
            "decision_utc": DEV_PHASE_START,
            "label_end_utc": DEV_PHASE_START + 4 * HOUR,
            "label_status": "valid",
            "label": "long",
            "forward_return": 0.02,
        }
        for inst in INSTRUMENTS
    ]
    ds_pq = ds_dir / "dataset.parquet"
    pq.write_table(pa.Table.from_pylist(ds_rows, schema=SCHEMA_V2), ds_pq)
    ds_sha = hashlib.sha256(ds_pq.read_bytes()).hexdigest()
    (ds_dir / "manifest.json").write_bytes(
        json.dumps({"schema_version": 2, "horizon_hours": 4, "dataset_file_sha256": ds_sha}).encode()
    )

    pr_rows = [
        {
            "inst_id": inst,
            "bar_open_utc": DEV_PHASE_START - HOUR,
            "decision_utc": DEV_PHASE_START,
            "label_end_utc": DEV_PHASE_START + 4 * HOUR,
            "fold_start_utc": DEV_PHASE_START,
            "p_short": 0.05,
            "p_no_trade": 0.15,
            "p_long": 0.80,
            "decision": "long",
            "abstention_reason": None,
            "label": "long",
            "label_status": "valid",
            "forward_return": 0.02,
        }
        for inst in INSTRUMENTS
    ]
    dev_pq = pr_dir / "development.parquet"
    pq.write_table(pa.Table.from_pylist(pr_rows, schema=DEV_SCHEMA), dev_pq)
    dev_sha = hashlib.sha256(dev_pq.read_bytes()).hexdigest()
    # Notice: holdout.parquet is deliberately NOT even written on disk; manifest carries its hash.
    (pr_dir / "manifest.json").write_bytes(
        json.dumps({
            "dataset_schema_version": 2,
            "horizon_hours": 4,
            "prediction_files": {
                "development": {"file_sha256": dev_sha},
                "holdout": {"file_sha256": "f" * 64},
            },
        }).encode()
    )

    orig_open = Path.open
    orig_read_bytes = Path.read_bytes
    orig_pq_read_table = pq.read_table

    def _guard_path(path_obj) -> None:
        text = str(path_obj).lower()
        if "holdout" in text or ".holdout-claim-ledger" in text:
            raise AssertionError(f"Forbidden holdout or claim-ledger access: {path_obj}")

    def guarded_open(self, *args, **kwargs):
        _guard_path(self)
        return orig_open(self, *args, **kwargs)

    def guarded_read_bytes(self):
        _guard_path(self)
        return orig_read_bytes(self)

    def guarded_pq_read_table(source, *args, **kwargs):
        if isinstance(source, (str, Path)):
            _guard_path(source)
        return orig_pq_read_table(source, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guarded_open)
    monkeypatch.setattr(Path, "read_bytes", guarded_read_bytes)
    monkeypatch.setattr(pq, "read_table", guarded_pq_read_table)

    loaded, prov = load_development_decisions_for_horizon(
        ds_dir, pr_dir, horizon_hours=4, development_round=3, verify_pinned_hashes=False
    )
    assert prov["holdout_parquet_sha256"] == "f" * 64
    assert all(len(loaded[inst]) == 1 for inst in INSTRUMENTS)
    assert not (tmp_path / "runs" / "stage-1" / ".holdout-claim-ledger").exists()
