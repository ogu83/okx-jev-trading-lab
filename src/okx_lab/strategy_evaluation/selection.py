"""DM6 15-candidate development net-PF selector, eligibility gates, and artifact loaders."""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from types import MappingProxyType

import pyarrow as pa
import pyarrow.parquet as pq

from okx_lab.direction_model.decisions import INFORMATIONAL_GRID, PROVISIONAL_TAU, decide
from okx_lab.direction_model.inputs import APPROVED_DATASETS, APPROVED_DATASETS_V2
from okx_lab.direction_model.splits import make_folds
from okx_lab.market_data.snapshot import canonical_json_sha256
from okx_lab.signal_dataset.inputs import HOUR, INSTRUMENTS, SNAPSHOT_ID

from .benchmarks import (
    PREDECLARED_SEEDS,
    evaluate_buy_and_hold_by_inst,
    evaluate_buy_and_hold_suite,
    evaluate_coin_flip,
    evaluate_combined_coin_flip,
)
from .engine import (
    BP_SCALE,
    DEV_PHASE_END,
    DEV_PHASE_START,
    ROUND_TRIP_COST_BP,
    CandleBar,
    DecisionRow,
    ExecutedTrade,
    FundingEvent,
    PhaseMarketData,
    build_development_market_data,
    simulate_candidate,
)
from .metrics import (
    COST_ASSUMPTIONS,
    beats_buy_and_hold_risk_adjusted,
    compute_maker_sensitivity,
    compute_profit_factor,
    exact_sum,
    summarize_combined_simulation,
    summarize_swap_simulation,
)

CANDIDATE_HORIZONS: tuple[int, ...] = (1, 4, 8)
CANDIDATE_TAUS: tuple[float, ...] = INFORMATIONAL_GRID
CANDIDATE_TAUS_EXACT: tuple[Fraction, ...] = (
    Fraction(40, 100),
    Fraction(45, 100),
    Fraction(50, 100),
    Fraction(55, 100),
    Fraction(60, 100),
)
MIN_TRADES_PER_SWAP = 200
PF_GATE_THRESHOLD = Fraction(6, 5)
DEVELOPMENT_ROUND = 2
MAX_DEVELOPMENT_ROUNDS = 3
SUPPORTED_DEVELOPMENT_ROUNDS: tuple[int, ...] = (2, 3)
STAGE1_TERMINAL_FAIL_VERDICT = "Stage 1 FAIL (development budget 3/3 exhausted)"
STAGE1_ELIGIBLE_AWAITING_HOLDOUT_VERDICT = (
    "PENDING_OGUZ_HOLDOUT_DECISION (development Round 3/3 ELIGIBLE; holdout unscored)"
)

APPROVED_STAGE0_MANIFEST_SHA256 = "e37e6bab28d27b56200998c5723dc885a917413dc7a759889bc85b2b0e438909"
APPROVED_PREDICTION_ARTIFACTS = MappingProxyType({
    1: MappingProxyType({
        "relative_dir": "runs/stage-1/direction-model",
        "manifest_sha256": "997de423c34d5d12834b344d8a94b49960b5421ac5666af1f87ca9847df4e8ec",
        "development_parquet_sha256": "5acb91df73826aa3d3a1f24b3e59b812a94381958f31902c1f6a899d983676a2",
        "holdout_parquet_sha256": "430c8473d59d48a4283021dc2d005f83ca09a51109685db39e81674ec64a3ec0",
    }),
    4: MappingProxyType({
        "relative_dir": "runs/stage-1/direction-model-4h",
        "manifest_sha256": "7f86368f3ae3462fb9412a1efc9a1dfb0ff9b6736e5926828924634fb5b4ddf7",
        "development_parquet_sha256": "91857b8acce96268742337fd0e404579c79196c834cee81652c84c9ad422bc0a",
        "holdout_parquet_sha256": "ac64206cf87c9a20204050832086a4732f60d652a508e964c8e33b1b045c344a",
    }),
    8: MappingProxyType({
        "relative_dir": "runs/stage-1/direction-model-8h",
        "manifest_sha256": "57c81f941f8cdd00f989556ad224a95715e70e2b8343feb10a1ea3aea88a4e34",
        "development_parquet_sha256": "699d54d9dcc613488fff28d83df04dcd47c7d978e1bdaa3f32f7442b85d58366",
        "holdout_parquet_sha256": "cb93ac02a7bc8ae13435a3371c3352e8114fbae7b601102eb1b447f5563cbe5b",
    }),
})

APPROVED_PREDICTION_ARTIFACTS_V2 = MappingProxyType({
    1: MappingProxyType({
        "relative_dir": "runs/stage-1/direction-model-v2-1h",
        "manifest_sha256": "74280c9b8dcdcf227cfa226bc6eca78245dabe5af269134caac3eb829df94fb0",
        "development_parquet_sha256": "fc3adc047e62b4710ac500e2b9c31b288a91a44cddda464db81682922b55459c",
        "holdout_parquet_sha256": "27f0725f1d2174ace29846f1b0fa17ce32da4b68f4ae1406df82bf172294b543",
    }),
    4: MappingProxyType({
        "relative_dir": "runs/stage-1/direction-model-v2-4h",
        "manifest_sha256": "dd6e5527763c882016187c953ba555c82eba6ca0a5fa7016e287867c95a0ce80",
        "development_parquet_sha256": "2b2ffc2a82bc72479dc1b6de84b62160cd98f2965aaca05b6bd546bd48497d98",
        "holdout_parquet_sha256": "dae60637cda125e063b32fbd554f0a68e2ce8009bc7a4077b794961e665e2966",
    }),
    8: MappingProxyType({
        "relative_dir": "runs/stage-1/direction-model-v2-8h",
        "manifest_sha256": "8697f42567ac0890b9c5a76e87081faf776b35da13d0aad2ab58144ec4eb7935",
        "development_parquet_sha256": "3b91632053147eaf1a0dd1bc430295d0adf215e66fac67b33c3f965b6c832294",
        "holdout_parquet_sha256": "af23b5b2f6dfce6d62f63a039478cd360a69bde5f3791cdf2f79c3e1731ca45c",
    }),
})

DATASETS_BY_ROUND = MappingProxyType({
    2: APPROVED_DATASETS,
    3: APPROVED_DATASETS_V2,
})
PREDICTIONS_BY_ROUND = MappingProxyType({
    2: APPROVED_PREDICTION_ARTIFACTS,
    3: APPROVED_PREDICTION_ARTIFACTS_V2,
})
EXPECTED_DATASET_SCHEMA_BY_ROUND = MappingProxyType({
    2: 1,
    3: 2,
})


def development_fold_starts() -> tuple[datetime, ...]:
    return tuple(f.start for f in make_folds(DEV_PHASE_END) if f.phase == "development")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_development_market_from_snapshot(
    snapshot_dir: Path,
    *,
    verify_pinned_manifest: bool = True,
) -> tuple[PhaseMarketData, dict]:
    """Verify Stage 0 snapshot digests and slice candles/funding strictly before the holdout wall."""
    manifest_bytes = (snapshot_dir / "manifest.json").read_bytes()
    manifest_sha = _sha256_bytes(manifest_bytes)
    if verify_pinned_manifest and manifest_sha != APPROVED_STAGE0_MANIFEST_SHA256:
        raise ValueError("Stage 0 snapshot manifest SHA-256 mismatch")
    manifest = json.loads(manifest_bytes)
    if manifest.get("snapshot_id") != SNAPSHOT_ID:
        raise ValueError(f"Expected Stage 0 snapshot {SNAPSHOT_ID}")

    digests = {"manifest.json": manifest_sha}

    def read_verified(meta: dict) -> bytes:
        path = (snapshot_dir / meta["path"]).resolve()
        if not path.is_relative_to(snapshot_dir.resolve()):
            raise ValueError(f"Snapshot path escapes snapshot root: {meta['path']}")
        raw = path.read_bytes()
        sha = _sha256_bytes(raw)
        if sha != meta["file_sha256"]:
            raise ValueError(f"Snapshot file SHA-256 mismatch: {meta['path']}")
        digests[meta["path"]] = sha
        return raw

    mask_doc = json.loads(read_verified(manifest["evidence"]["hourly_mask"]))
    outages_doc = json.loads(read_verified(manifest["evidence"]["outages"]))
    if (
        canonical_json_sha256(outages_doc) != mask_doc["outage_list_canonical_sha256"]
        or mask_doc["outage_list_canonical_sha256"] != manifest["digests"]["outage_list_canonical_sha256"]
    ):
        raise ValueError("Stage 0 outage mask provenance mismatch")

    masked_by_inst = {
        inst: {datetime.fromisoformat(ts) for ts in mask_doc["masked_hours_utc"][inst]}
        for inst in INSTRUMENTS
    }

    # Structural pre-engine slice: filter Parquet rows strictly to the development slice before decoding.
    candle_bytes = read_verified(manifest["series"]["candles"])
    candle_tbl = pq.read_table(
        pa.BufferReader(candle_bytes),
        columns=["inst_id", "open_time", "close_time", "close", "is_masked"],
        filters=[("open_time", ">=", DEV_PHASE_START - HOUR), ("open_time", "<", DEV_PHASE_END)],
    )
    candles = []
    for row in candle_tbl.to_pylist():
        inst = row["inst_id"]
        if row["is_masked"] != (row["open_time"] in masked_by_inst[inst]):
            raise ValueError(f"Candle mask disagrees with hourly_mask.json for {inst} at {row['open_time']}")
        candles.append(
            CandleBar(
                inst_id=inst,
                open_time=row["open_time"],
                close_time=row["close_time"],
                close=row["close"],
                is_masked=row["is_masked"],
            )
        )

    funding_bytes = read_verified(manifest["series"]["funding"])
    funding_tbl = pq.read_table(
        pa.BufferReader(funding_bytes),
        columns=["inst_id", "settlement_time", "realized_rate"],
        filters=[("settlement_time", ">", DEV_PHASE_START - HOUR), ("settlement_time", "<=", DEV_PHASE_END)],
    )
    funding = [
        FundingEvent(
            inst_id=row["inst_id"],
            settlement_time=row["settlement_time"],
            realized_rate=row["realized_rate"],
        )
        for row in funding_tbl.to_pylist()
    ]

    market = build_development_market_data(
        candles, funding, phase_start_utc=DEV_PHASE_START, phase_end_utc=DEV_PHASE_END
    )
    return market, digests


def _validate_development_round(development_round: int) -> None:
    if type(development_round) is not int or development_round not in SUPPORTED_DEVELOPMENT_ROUNDS:
        raise ValueError(f"Supported development evaluation rounds are {SUPPORTED_DEVELOPMENT_ROUNDS}")


def load_development_decisions_for_horizon(
    dataset_dir: Path,
    prediction_dir: Path,
    *,
    horizon_hours: int,
    development_round: int = DEVELOPMENT_ROUND,
    verify_pinned_hashes: bool = True,
) -> tuple[dict[str, tuple[DecisionRow, ...]], dict]:
    """Load development probabilities and point-in-time candle availability without reading any labels."""
    _validate_development_round(development_round)
    if horizon_hours not in CANDIDATE_HORIZONS:
        raise ValueError(f"Unsupported candidate horizon: {horizon_hours}")
    if prediction_dir.suffix == ".parquet" or "holdout" in prediction_dir.name.lower():
        raise ValueError("Strategy development loader refuses direct Parquet or holdout paths")

    expected_schema_version = EXPECTED_DATASET_SCHEMA_BY_ROUND[development_round]
    ds_manifest_bytes = (dataset_dir / "manifest.json").read_bytes()
    ds_manifest_sha = _sha256_bytes(ds_manifest_bytes)
    ds_manifest = json.loads(ds_manifest_bytes)
    ds_parquet_bytes = (dataset_dir / "dataset.parquet").read_bytes()
    ds_parquet_sha = _sha256_bytes(ds_parquet_bytes)

    if verify_pinned_hashes:
        pinned_ds = DATASETS_BY_ROUND[development_round][horizon_hours]
        if (
            ds_manifest_sha != pinned_ds["manifest_sha256"]
            or ds_parquet_sha != pinned_ds["parquet_sha256"]
            or ds_manifest.get("schema_version") != expected_schema_version
        ):
            raise ValueError(
                f"Pinned Round {development_round} {horizon_hours}h signal-dataset SHA-256 mismatch"
            )
    else:
        if ds_manifest.get("dataset_file_sha256") != ds_parquet_sha:
            raise ValueError(f"Dataset Parquet SHA-256 mismatch for {horizon_hours}h")
        if development_round == 3 and ds_manifest.get("schema_version") != 2:
            raise ValueError("Round 3 requires Schema Version 2 signal dataset")

    if ds_manifest.get("horizon_hours") != horizon_hours:
        raise ValueError(f"Dataset horizon mismatch: expected {horizon_hours}")

    # Read ONLY range_fraction_1h in the development window to establish candle availability;
    # label, label_status, and forward_return columns are never read.
    avail_tbl = pq.read_table(
        pa.BufferReader(ds_parquet_bytes),
        columns=["inst_id", "decision_utc", "range_fraction_1h"],
        filters=[("decision_utc", ">=", DEV_PHASE_START), ("decision_utc", "<", DEV_PHASE_END)],
    )
    availability = {
        (row["inst_id"], row["decision_utc"]): (row["range_fraction_1h"] is not None)
        for row in avail_tbl.to_pylist()
    }

    pred_manifest_bytes = (prediction_dir / "manifest.json").read_bytes()
    pred_manifest_sha = _sha256_bytes(pred_manifest_bytes)
    pred_manifest = json.loads(pred_manifest_bytes)
    dev_parquet_bytes = (prediction_dir / "development.parquet").read_bytes()
    dev_parquet_sha = _sha256_bytes(dev_parquet_bytes)
    # Never open holdout.parquet during evaluate-development; validate its pinned digest from manifest.json.
    holdout_parquet_sha = (
        pred_manifest.get("prediction_files", {}).get("holdout", {}).get("file_sha256")
    )
    if not isinstance(holdout_parquet_sha, str) or not holdout_parquet_sha:
        raise ValueError(f"Prediction manifest missing holdout file_sha256 for {horizon_hours}h")

    if verify_pinned_hashes:
        pinned_pred = PREDICTIONS_BY_ROUND[development_round][horizon_hours]
        if (
            pred_manifest_sha != pinned_pred["manifest_sha256"]
            or dev_parquet_sha != pinned_pred["development_parquet_sha256"]
            or holdout_parquet_sha != pinned_pred["holdout_parquet_sha256"]
            or (development_round == 3 and pred_manifest.get("dataset_schema_version") != 2)
        ):
            raise ValueError(
                f"Pinned Round {development_round} {horizon_hours}h direction-model artifact SHA-256 mismatch"
            )
    elif development_round == 3 and pred_manifest.get("dataset_schema_version") != 2:
        raise ValueError("Round 3 requires dataset_schema_version == 2 prediction artifact")

    if (
        pred_manifest.get("horizon_hours") != horizon_hours
        or pred_manifest.get("prediction_files", {}).get("development", {}).get("file_sha256")
        != dev_parquet_sha
    ):
        raise ValueError(f"Prediction manifest disagrees with files for {horizon_hours}h")

    # Read ONLY probability and key columns from development.parquet; never load label or forward_return.
    dev_tbl = pq.read_table(
        pa.BufferReader(dev_parquet_bytes),
        columns=[
            "inst_id",
            "bar_open_utc",
            "decision_utc",
            "fold_start_utc",
            "p_short",
            "p_no_trade",
            "p_long",
        ],
    )
    by_inst: dict[str, list[DecisionRow]] = {inst: [] for inst in INSTRUMENTS}
    for row in dev_tbl.to_pylist():
        dt = row["decision_utc"]
        if not (DEV_PHASE_START <= dt < DEV_PHASE_END):
            raise ValueError(f"Development prediction timestamp outside development phase: {dt}")
        key = (row["inst_id"], dt)
        if key not in availability:
            raise ValueError(f"Missing dataset availability join key: {key}")
        by_inst[row["inst_id"]].append(
            DecisionRow(
                inst_id=row["inst_id"],
                bar_open_utc=row["bar_open_utc"],
                decision_utc=dt,
                fold_start_utc=row["fold_start_utc"],
                p_short=float(row["p_short"]),
                p_no_trade=float(row["p_no_trade"]),
                p_long=float(row["p_long"]),
                available=availability[key],
                phase="development",
            )
        )

    provenance = {
        "horizon_hours": horizon_hours,
        "dataset_manifest_sha256": ds_manifest_sha,
        "dataset_file_sha256": ds_parquet_sha,
        "prediction_manifest_sha256": pred_manifest_sha,
        "development_parquet_sha256": dev_parquet_sha,
        "holdout_parquet_sha256": holdout_parquet_sha,
    }
    return {inst: tuple(rows) for inst, rows in by_inst.items()}, provenance


PRICE_INVARIANT_TOLERANCE_BP = Fraction(1, 10**9)


def verify_provisional_decision_reproduction(
    decisions_by_horizon: Mapping[int, Mapping[str, Sequence[DecisionRow]]],
    prediction_dirs: Mapping[int, Path],
) -> dict:
    """Recompute decide(..., tau=0.45) on every development row and require exact match with exported decision."""
    horizons_out = {}
    for horizon in CANDIDATE_HORIZONS:
        tbl = pq.read_table(
            prediction_dirs[horizon] / "development.parquet",
            columns=["inst_id", "decision_utc", "decision", "abstention_reason"],
        )
        exported = {
            (r["inst_id"], r["decision_utc"]): (r["decision"], r["abstention_reason"])
            for r in tbl.to_pylist()
        }
        loaded = [row for inst in INSTRUMENTS for row in decisions_by_horizon[horizon][inst]]
        if len(loaded) != len(exported):
            raise ValueError(
                f"Decision reproduction row count mismatch for {horizon}h: {len(loaded)} vs {len(exported)}"
            )
        mismatches = 0
        for row in loaded:
            recomputed = decide(
                (row.p_short, row.p_no_trade, row.p_long), row.available, PROVISIONAL_TAU
            )
            if recomputed != exported.get((row.inst_id, row.decision_utc)):
                mismatches += 1
        if mismatches:
            raise ValueError(f"Decision reproduction mismatch on {horizon}h: {mismatches} rows")
        horizons_out[str(horizon)] = {
            "rows_checked": len(loaded),
            "mismatches": 0,
            "passed": True,
        }
    return {
        "passed": True,
        "provisional_tau": PROVISIONAL_TAU,
        "horizons": horizons_out,
    }


def verify_price_invariant_against_datasets(
    trades_by_horizon: Mapping[int, Sequence[ExecutedTrade]],
    dataset_dirs: Mapping[int, Path],
) -> dict:
    """Separate post-simulation check verifying gross_price_bp against dataset forward_return (counts/pass only)."""
    horizons_out = {}
    total_checked = 0
    total_halt_skipped = 0
    for horizon in CANDIDATE_HORIZONS:
        tbl = pq.read_table(
            dataset_dirs[horizon] / "dataset.parquet",
            columns=["inst_id", "decision_utc", "forward_return"],
            filters=[("decision_utc", ">=", DEV_PHASE_START), ("decision_utc", "<", DEV_PHASE_END)],
        )
        forward_by_key = {
            (r["inst_id"], r["decision_utc"]): r["forward_return"] for r in tbl.to_pylist()
        }
        checked = 0
        halt_skipped = 0
        mismatches = 0
        for trade in trades_by_horizon[horizon]:
            if trade.halt_extended:
                halt_skipped += 1
                continue
            fwd = forward_by_key.get((trade.inst_id, trade.entry_utc))
            sign = 1 if trade.direction == "long" else -1
            if fwd is None or abs(trade.gross_price_bp - BP_SCALE * sign * Fraction(fwd)) > PRICE_INVARIANT_TOLERANCE_BP:
                mismatches += 1
            checked += 1
        if mismatches:
            raise ValueError(f"Price invariant mismatch on {horizon}h: {mismatches} trades")
        horizons_out[str(horizon)] = {
            "trades_checked": checked,
            "halt_extended_trades_skipped": halt_skipped,
            "mismatches": 0,
            "passed": True,
        }
        total_checked += checked
        total_halt_skipped += halt_skipped
    return {
        "passed": True,
        "precision_basis": (
            "dataset.parquet stores forward_return as IEEE-754 float64; verified "
            "|gross_price_bp - 10000 * s * forward_return| <= 1e-9 bp on every non-halt trade"
        ),
        "total_trades_checked": total_checked,
        "total_halt_extended_trades_skipped": total_halt_skipped,
        "horizons": horizons_out,
    }


def verify_market_slice_facts(
    market: PhaseMarketData,
    *,
    expected_masked_hours: int = 0,
    expected_settlements: int = 1647,
    require_wall_settlement: bool = True,
) -> dict:
    """Verify development market slice structural counts and wall boundaries (no PnL)."""
    swaps_out = {}
    for inst in INSTRUMENTS:
        all_bars = market.candles_for(inst)
        phase_bars = [b for b in all_bars if market.phase_start_utc <= b.open_time < market.phase_end_utc]
        masked_count = sum(b.is_masked for b in all_bars)
        settlements = market.funding_in_interval(inst, market.phase_start_utc, market.phase_end_utc)
        stored_funding = market.funding_for(inst)
        includes_wall = any(ev.settlement_time == market.phase_end_utc for ev in settlements)
        no_post_wall_funding = all(ev.settlement_time <= market.phase_end_utc for ev in stored_funding)
        no_post_wall_candles = all(
            b.open_time < market.phase_end_utc and b.close_time <= market.phase_end_utc
            for b in all_bars
        )
        if masked_count != expected_masked_hours:
            raise ValueError(f"{inst}: expected {expected_masked_hours} masked hours, got {masked_count}")
        if len(settlements) != expected_settlements:
            raise ValueError(
                f"{inst}: expected {expected_settlements} funding settlements in phase, got {len(settlements)}"
            )
        if require_wall_settlement and not includes_wall:
            raise ValueError(f"{inst}: missing boundary funding settlement at {market.phase_end_utc.isoformat()}")
        if not no_post_wall_funding or not no_post_wall_candles:
            raise ValueError(f"{inst}: post-wall holdout data detected in PhaseMarketData")
        swaps_out[inst] = {
            "phase_candle_count": len(phase_bars),
            "slice_candle_count": len(all_bars),
            "masked_hours": masked_count,
            "funding_settlements_in_phase": len(settlements),
            "includes_phase_end_settlement": includes_wall,
            "no_post_wall_funding": no_post_wall_funding,
            "no_post_wall_candles": no_post_wall_candles,
            "passed": True,
        }
    return {
        "passed": True,
        "phase_start_utc": market.phase_start_utc.isoformat(),
        "phase_end_utc": market.phase_end_utc.isoformat(),
        "swaps": swaps_out,
    }


def _candidate_rank_key(
    btc_pf: tuple[Fraction | None, bool],
    eth_pf: tuple[Fraction | None, bool],
    btc_total_bp: Fraction,
    eth_total_bp: Fraction,
    tau_exact: Fraction,
    horizon_hours: int,
) -> tuple[int, Fraction, Fraction, Fraction, int]:
    """Exact comparison tuple maximizing unweighted mean swap net PF, then higher tau, then longer H."""
    b_val, b_inf = btc_pf
    e_val, e_inf = eth_pf
    mean_bp = (btc_total_bp + eth_total_bp) / 2
    if b_inf and e_inf:
        return (2, Fraction(0), mean_bp, tau_exact, horizon_hours)
    if b_inf or e_inf:
        finite = e_val if b_inf else b_val
        assert finite is not None
        return (1, finite, mean_bp, tau_exact, horizon_hours)
    assert b_val is not None and e_val is not None
    return (0, (b_val + e_val) / 2, Fraction(0), tau_exact, horizon_hours)


def _summarize_trade_decomposition(trades: Sequence[ExecutedTrade]) -> dict:
    """Informational Round 3 breakdown of gross PF, funding bp, and executed-trade hit rates."""
    count = len(trades)
    gross_bps = [t.gross_price_bp for t in trades]
    gross_pf, inf_gross_pf = compute_profit_factor(gross_bps)
    total_gross = exact_sum(gross_bps)
    total_fee_slip = exact_sum([t.fee_slippage_bp for t in trades])
    total_funding = exact_sum([t.funding_bp for t in trades])
    return {
        "cost_assumptions": dict(COST_ASSUMPTIONS),
        "trade_count": count,
        "gross_pf": float(gross_pf) if gross_pf is not None else None,
        "infinite_gross_profit_factor": inf_gross_pf,
        "total_gross_price_bp": float(total_gross),
        "total_fee_slippage_bp": float(total_fee_slip),
        "total_funding_bp": float(total_funding),
        "net_win_rate": (sum(t.net_bp > 0 for t in trades) / count) if count else None,
        "label_hit_rate": (
            sum(t.gross_price_bp > ROUND_TRIP_COST_BP for t in trades) / count
        )
        if count
        else None,
        "gross_direction_hit_rate": (
            sum(t.gross_price_bp > 0 for t in trades) / count
        )
        if count
        else None,
    }


def evaluate_development_grid_with_trades(
    decisions_by_horizon: Mapping[int, Mapping[str, Sequence[DecisionRow]]],
    market: PhaseMarketData,
    *,
    fold_starts: Sequence[datetime],
    development_round: int = DEVELOPMENT_ROUND,
    min_trades_per_swap: int = MIN_TRADES_PER_SWAP,
    seeds: Sequence[int] = PREDECLARED_SEEDS,
    include_maker_sensitivity: bool = True,
    progress: Callable[[str], None] | None = None,
) -> tuple[dict, dict[int, tuple[ExecutedTrade, ...]]]:
    """Evaluate all 15 (H, tau) candidates on development only and return report plus executed trades."""
    _validate_development_round(development_round)
    if set(decisions_by_horizon) != set(CANDIDATE_HORIZONS):
        raise ValueError(f"Expected all three candidate horizons {CANDIDATE_HORIZONS}")

    bh_by_inst = evaluate_buy_and_hold_by_inst(market)
    bh_suite = evaluate_buy_and_hold_suite(market)

    candidates_out: list[dict] = []
    trades_by_horizon: dict[int, list[ExecutedTrade]] = {h: [] for h in CANDIDATE_HORIZONS}
    best_key: tuple[int, Fraction, Fraction, Fraction, int] | None = None
    best_candidate: dict | None = None

    for horizon in CANDIDATE_HORIZONS:
        for tau, tau_exact in zip(CANDIDATE_TAUS, CANDIDATE_TAUS_EXACT, strict=True):
            candidate_started = time.perf_counter()
            sims = simulate_candidate(
                decisions_by_horizon[horizon], market, horizon_hours=horizon, tau=tau
            )
            for inst in INSTRUMENTS:
                trades_by_horizon[horizon].extend(sims[inst].trades)
            swap_metrics = {
                inst: summarize_swap_simulation(sims[inst], market, fold_starts=fold_starts)
                for inst in INSTRUMENTS
            }
            combined_metrics = summarize_combined_simulation(
                sims, swap_metrics, fold_starts=fold_starts
            )
            coin_flips = {
                inst: evaluate_coin_flip(
                    sims[inst].trades,
                    inst_id=inst,
                    model_pf=(swap_metrics[inst].net_pf, swap_metrics[inst].infinite_profit_factor),
                    seeds=seeds,
                )
                for inst in INSTRUMENTS
            }
            combined_coin_flip = evaluate_combined_coin_flip(
                coin_flips,
                model_combined_pf=(
                    combined_metrics.net_pf,
                    combined_metrics.infinite_profit_factor,
                ),
            )

            qualifies = all(
                swap_metrics[inst].trade_count >= min_trades_per_swap
                and (swap_metrics[inst].infinite_profit_factor or swap_metrics[inst].net_pf is not None)
                for inst in INSTRUMENTS
            )

            btc_m = swap_metrics["BTC-USDT-SWAP"]
            eth_m = swap_metrics["ETH-USDT-SWAP"]
            if btc_m.infinite_profit_factor or eth_m.infinite_profit_factor:
                mean_pf_float = None
                infinite_mean_pf = (
                    (btc_m.infinite_profit_factor or btc_m.net_pf is not None)
                    and (eth_m.infinite_profit_factor or eth_m.net_pf is not None)
                )
            elif btc_m.net_pf is not None and eth_m.net_pf is not None:
                mean_pf_float = float((btc_m.net_pf + eth_m.net_pf) / 2)
                infinite_mean_pf = False
            else:
                mean_pf_float = None
                infinite_mean_pf = False

            per_swap_gates = {}
            for inst in INSTRUMENTS:
                sm = swap_metrics[inst]
                bh = bh_by_inst[inst]
                cf = coin_flips[inst]
                pf_ok = sm.infinite_profit_factor or (
                    sm.net_pf is not None and sm.net_pf > PF_GATE_THRESHOLD
                )
                bh_ok = beats_buy_and_hold_risk_adjusted(
                    model_total_bp=sm.total_net_bp,
                    model_dd_bp=sm.max_drawdown_bp,
                    benchmark_total_bp=bh.total_net_bp,
                    benchmark_dd_bp=bh.max_drawdown_bp,
                )
                cf_ok = cf.exceeds_p95
                per_swap_gates[inst] = {
                    "net_pf_above_1_2": pf_ok,
                    "beats_buy_and_hold_risk_adjusted": bh_ok,
                    "exceeds_coin_flip_p95": cf_ok,
                    "all_passed": pf_ok and bh_ok and cf_ok,
                }

            entry: dict[str, object] = {
                "horizon_hours": horizon,
                "tau": tau,
                "qualifies": qualifies,
                "unweighted_mean_swap_net_pf": mean_pf_float,
                "infinite_mean_swap_net_pf": infinite_mean_pf,
                "swaps": {inst: swap_metrics[inst].to_dict() for inst in INSTRUMENTS},
                "combined": combined_metrics.to_dict(),
                "coin_flip": {
                    **{inst: coin_flips[inst].to_dict() for inst in INSTRUMENTS},
                    "combined": combined_coin_flip.to_dict(),
                },
                "eligibility_checks": {
                    "swaps": per_swap_gates,
                    "all_swaps_passed": all(g["all_passed"] for g in per_swap_gates.values()),
                },
            }
            if include_maker_sensitivity:
                entry["maker_sensitivity"] = {
                    "swaps": {
                        inst: compute_maker_sensitivity(sims[inst].trades) for inst in INSTRUMENTS
                    },
                    "combined": compute_maker_sensitivity(
                        [t for inst in INSTRUMENTS for t in sims[inst].trades]
                    ),
                }
            if development_round == 3:
                entry["trade_decomposition"] = {
                    "swaps": {
                        inst: _summarize_trade_decomposition(sims[inst].trades)
                        for inst in INSTRUMENTS
                    },
                    "combined": _summarize_trade_decomposition(
                        [t for inst in INSTRUMENTS for t in sims[inst].trades]
                    ),
                }

            candidates_out.append(entry)
            if progress is not None:
                progress(
                    f"candidate H={horizon} tau={tau:.2f} done "
                    f"elapsed_s={time.perf_counter() - candidate_started:.1f}"
                )

            if qualifies:
                rank_key = _candidate_rank_key(
                    (btc_m.net_pf, btc_m.infinite_profit_factor),
                    (eth_m.net_pf, eth_m.infinite_profit_factor),
                    btc_m.total_net_bp,
                    eth_m.total_net_bp,
                    tau_exact,
                    horizon,
                )
                if best_key is None or rank_key > best_key:
                    best_key = rank_key
                    best_candidate = entry

    round_fail_token = "DM6_ROUND_FAIL" if development_round == 2 else "DM7_ROUND_FAIL"
    if best_candidate is None:
        selection_status = "INCONCLUSIVE"
        eligibility_status = "INCONCLUSIVE"
        selected_h = None
        selected_tau = None
    else:
        selection_status = "SELECTED"
        selected_h = best_candidate["horizon_hours"]
        selected_tau = best_candidate["tau"]
        checks = best_candidate["eligibility_checks"]
        assert isinstance(checks, dict)
        eligibility_status = "ELIGIBLE" if checks["all_swaps_passed"] else round_fail_token

    report = {
        "phase": "development",
        "phase_start_utc": market.phase_start_utc.isoformat(),
        "phase_end_utc": market.phase_end_utc.isoformat(),
        "development_round": development_round,
        "max_development_rounds": MAX_DEVELOPMENT_ROUNDS,
        "horizon_configurations_attempted": len(CANDIDATE_HORIZONS),
        "candidate_count": len(candidates_out),
        "minimum_trades_per_swap": min_trades_per_swap,
        "selection_rule": (
            "Maximize exact unweighted mean swap development net profit factor among candidates "
            "with at least 200 non-overlapping trades per swap; break exact ties by higher tau, "
            "then longer H."
        ),
        "eligibility_rule": (
            "Selected candidate must achieve net_pf > 1.2, beat funded long buy-and-hold on "
            "hourly mark-to-market risk-adjusted return (total_net_bp / max_drawdown_bp with "
            "total_net_bp > 0), and exceed the 95th percentile (>= 951 / 1,000 seeds) of the "
            "coin-flip net_pf distribution on each swap."
        ),
        "coin_flip_seed_base": seeds[0] if seeds else None,
        "coin_flip_seed_count": len(seeds),
        "buy_and_hold": bh_suite,
        "candidates": candidates_out,
        "selection_status": selection_status,
        "selected_horizon_hours": selected_h,
        "selected_tau": selected_tau,
        "eligibility_status": eligibility_status,
        "generated_at_utc_note": "Deterministic offline evaluation; timestamps omitted for byte replay.",
    }
    if development_round == 3:
        report["stage1_terminal_verdict"] = (
            STAGE1_ELIGIBLE_AWAITING_HOLDOUT_VERDICT
            if eligibility_status == "ELIGIBLE"
            else STAGE1_TERMINAL_FAIL_VERDICT
        )
    return report, {h: tuple(items) for h, items in trades_by_horizon.items()}


def evaluate_development_grid(
    decisions_by_horizon: Mapping[int, Mapping[str, Sequence[DecisionRow]]],
    market: PhaseMarketData,
    *,
    fold_starts: Sequence[datetime],
    development_round: int = DEVELOPMENT_ROUND,
    min_trades_per_swap: int = MIN_TRADES_PER_SWAP,
    seeds: Sequence[int] = PREDECLARED_SEEDS,
    include_maker_sensitivity: bool = True,
    progress: Callable[[str], None] | None = None,
) -> dict:
    """Evaluate all 15 (H, tau) candidates on development only and apply selection and eligibility rules."""
    report, _ = evaluate_development_grid_with_trades(
        decisions_by_horizon,
        market,
        fold_starts=fold_starts,
        development_round=development_round,
        min_trades_per_swap=min_trades_per_swap,
        seeds=seeds,
        include_maker_sensitivity=include_maker_sensitivity,
        progress=progress,
    )
    return report
