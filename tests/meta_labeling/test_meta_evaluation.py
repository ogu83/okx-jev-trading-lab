from datetime import timedelta
from decimal import Decimal
from fractions import Fraction

import pytest

from okx_lab.direction_model.splits import DEV_START, HOLDOUT_START
from okx_lab.market_data.instruments import INSTRUMENTS
from okx_lab.meta_labeling import __main__ as cli
from okx_lab.meta_labeling.barriers import BARRIERS
from okx_lab.meta_labeling.evaluation import (
    Candidate, Cell, SwapScore, build_market, evaluate_grid, execute, gate_checks, select_candidate, summarize,
)
from okx_lab.meta_labeling.model import DELTAS, Opportunity, Prediction, PredictionRun
from okx_lab.strategy_evaluation.benchmarks import (
    PREDECLARED_SEEDS, coin_flip_directions, evaluate_coin_flip,
)
from okx_lab.strategy_evaluation.metrics import hourly_mtm_equity_curve
from okx_lab.signal_dataset.inputs import HOUR, Funding, Hour, Inputs

INST = INSTRUMENTS[0]
PHASE_END = DEV_START + 16 * HOUR
BARRIER = "symmetric_8h"


def example():
    prices = {1: "100 113 99 100", 2: "100 101 87 100", 4: "100 101 87 100"}
    chosen = ((0, -1, 0.25), (1, 1, 0.625), (2, 1, 0.625), (4, -1, 0.75))
    hours, funding, predictions = {}, {}, {}
    for inst in INSTRUMENTS:
        bars = [
            Hour(inst, DEV_START + i * HOUR,
                 ohlc=tuple(Decimal(x) for x in prices.get(i, "100 101 99 100").split()))
            for i in range(-1, 16)
        ]
        hours[inst] = tuple(bars)
        funding[inst] = tuple(
            Funding(DEV_START + timedelta(minutes=minute), Decimal(rate))
            for minute, rate in ((0, "0.001"), (60, "0.0001"), (120, "0.0002"), (181, "0.0003"))
        )
        predictions[inst] = tuple(
            Prediction(Opportunity(bars[i], side, {"realized_volatility_24h": 0.0625}),
                       DEV_START, probability, Fraction(1, 2))
            for i, side, probability in chosen
        )
    return Inputs(hours, funding, {"manifest.json": "fixture-pin"}, "mask", {}), predictions


def test_variable_exits_non_overlap_and_back_to_back_entry_and_boundary_funding():
    inputs, predictions = example()
    market = build_market(inputs, phase_end_utc=PHASE_END)
    primary = execute(predictions[INST], inputs.hours[INST], market, BARRIERS[BARRIER], delta=None)
    assert [trade.entry_utc for trade in primary] == [DEV_START, DEV_START + 2 * HOUR, DEV_START + 4 * HOUR]
    first, second, _ = primary
    assert first.actual_exit_utc == second.entry_utc
    assert first.exit_price == Decimal("112.5")
    assert first.extension_hours == 0
    assert [event.settlement_time for event in first.funding_settlements] == [
        DEV_START + HOUR, DEV_START + 2 * HOUR,
    ]
    assert not second.funding_settlements
    assert [trade.net_bp for trade in primary] == [-1261, -1264, 1236]


def test_independent_primary_book_frees_different_filtered_entry_and_mtm():
    inputs, predictions = example()
    market = build_market(inputs, phase_end_utc=PHASE_END)
    filtered = execute(predictions[INST], inputs.hours[INST], market, BARRIERS[BARRIER], delta=DELTAS[1])
    primary = execute(predictions[INST], inputs.hours[INST], market, BARRIERS[BARRIER], delta=None)
    assert filtered[0].entry_utc == DEV_START + HOUR
    assert primary[0].entry_utc == DEV_START
    assert [trade.net_bp for trade in filtered] == [1234, -1264, 1236]
    stats = summarize(filtered, market, INST)
    assert stats.total_net_bp == 1206
    assert hourly_mtm_equity_curve(filtered, market, inst_id=INST)[:7] == (
        0, 0, -7, 1227, -30, -37, 1206,
    )
    assert stats.max_drawdown_bp == 1264
    assert stats.profit_factor == (Fraction(2470, 1264), False)


def test_coin_flip_uses_stage1_stream_over_same_fills_and_funding():
    inputs, predictions = example()
    market = build_market(inputs, phase_end_utc=PHASE_END)
    trades = execute(predictions[INST], inputs.hours[INST], market, BARRIERS[BARRIER], delta=DELTAS[1])
    score = summarize(trades, market, INST)
    flip = evaluate_coin_flip(trades, inst_id=INST, model_pf=score.profit_factor)
    for index in (0, 27, 999):
        directions = coin_flip_directions(PREDECLARED_SEEDS[index], INST, len(trades))
        nets = [(-1 if side != trade.direction else 1) * (trade.gross_price_bp + trade.funding_bp) - 14
                for side, trade in zip(directions, trades, strict=True)]
        assert Fraction(flip.scaled_wins[index] - flip.scaled_losses[index], flip.scaled_denominator) == sum(nets)
    run = PredictionRun({(rule, barrier): predictions for rule in ("momentum_24h", "momentum_168h")
                         for barrier in BARRIERS}, {"phase_end_utc": PHASE_END.isoformat()})
    report = evaluate_grid(run, inputs)
    chosen = next(cell for cell in report["candidates"] if cell["cell"] == {
        "rule": "momentum_24h", "barrier": BARRIER, "delta": "0.05",
    })
    assert len(report["candidates"]) == 12
    assert chosen["swaps"][INST]["coin_flip"]["beaten_seeds"] == flip.beaten_seeds
    assert chosen["swaps"][INST]["coin_flip"]["seed_count"] == 1000
    assert chosen["swaps"][INST]["primary"]["trade_count"] == 3
    assert report["eligibility_status"] == "INCONCLUSIVE"


def test_full_grid_reports_gross_pf_funding_and_resolved_exit_counts():
    inputs, predictions = example()
    run = PredictionRun({(rule, barrier): predictions for rule in ("momentum_24h", "momentum_168h")
                         for barrier in BARRIERS}, {"phase_end_utc": PHASE_END.isoformat()})
    report = evaluate_grid(run, inputs)
    baseline = report["primary_baselines"]["momentum_24h/symmetric_8h"][INST]
    assert baseline["funding_bp"] == 3
    filtered = next(row["swaps"][INST]["filtered"] for row in report["candidates"] if row["cell"] == {
        "rule": "momentum_24h", "barrier": BARRIER, "delta": "0.05",
    })
    assert filtered["funding_bp"] == -2
    assert filtered["gross_pf"] == 2.0
    assert filtered["infinite_gross_profit_factor"] is False
    assert filtered["exit_counts"] == {
        "take_profit": 2, "stop_loss": 1, "time_limit": 0, "time_limit_halt_extended": 0,
    }
    assert all(
        sum(swap["filtered"]["exit_counts"].values()) == swap["filtered"]["trade_count"]
        for row in report["candidates"] for swap in row["swaps"].values()
    )


def score(pf=Fraction(2), *, infinite=False, trades=200, net=100, dd=10):
    return SwapScore(trades, (pf, infinite), Fraction(net), Fraction(dd))


def test_all_four_exact_gates_and_infinite_primary_tie():
    def gates(filtered, primary, beaten=951, benchmark_net=50, benchmark_dd=10):
        return gate_checks(filtered, primary, buy_hold_net=Fraction(benchmark_net),
                           buy_hold_dd=Fraction(benchmark_dd), beaten_seeds=beaten)

    assert all(gates(score(), score(Fraction(1))).values())
    assert not gates(score(Fraction(6, 5)), score(Fraction(1)))["net_pf"]
    assert not gates(score(net=0), score(Fraction(1)))["buy_and_hold"]
    assert not gates(score(net=50), score(Fraction(1)))["buy_and_hold"]
    assert not gates(score(dd=0), score(Fraction(1)), benchmark_dd=0)["buy_and_hold"]
    assert not gates(score(), score(Fraction(1)), beaten=950)["coin_flip"]
    assert not gates(score(), score())["primary_alone"]
    assert not gates(score(), score(None))["primary_alone"]
    assert not gates(score(None, infinite=True), score(None, infinite=True))["primary_alone"]


def candidate(rule="momentum_24h", barrier=BARRIER, delta=DELTAS[0], *, value=None, passed=True):
    value = score() if value is None else value
    checks = {
        inst: gate_checks(value, score(Fraction(1)), buy_hold_net=Fraction(50),
                          buy_hold_dd=Fraction(10), beaten_seeds=951 if passed else 950)
        for inst in INSTRUMENTS
    }
    return Candidate(Cell(rule, barrier, delta), dict.fromkeys(INSTRUMENTS, value), checks)


def test_qualification_floor_defined_pf_and_verdicts_without_fallback():
    assert select_candidate([candidate(value=score(trades=199)), candidate(value=score(None))]) == (
        None, "INCONCLUSIVE",
    )
    best_fail = candidate(delta=DELTAS[1], value=score(Fraction(3)), passed=False)
    eligible = candidate()
    assert select_candidate([eligible, best_fail]) == (best_fail, "ROUND_FAIL")
    assert select_candidate([eligible]) == (eligible, "ELIGIBLE")


def test_exact_tie_breaks_use_delta_then_deadline_then_lookback():
    high_delta = candidate("momentum_168h", "symmetric_24h", DELTAS[-1])
    short_hold = candidate("momentum_168h", BARRIER, DELTAS[-1])
    short_lookback = candidate("momentum_24h", BARRIER, DELTAS[-1])
    assert select_candidate([candidate(), high_delta])[0] == high_delta
    assert select_candidate([high_delta, short_hold])[0] == short_hold
    assert select_candidate([short_hold, short_lookback])[0] == short_lookback
    infinity = candidate("momentum_168h", value=score(None, infinite=True))
    assert select_candidate([short_lookback, infinity])[0] == infinity


def cli_fixture(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "_repo_root", lambda: tmp_path)
    monkeypatch.setattr(cli, "_verify_revisions", lambda: "code")
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    return snapshot


def test_cli_rejects_tampered_manifest_before_claim(tmp_path, monkeypatch, capsys):
    snapshot = cli_fixture(tmp_path, monkeypatch)
    (snapshot / "manifest.json").write_text("{}", encoding="ascii")
    with pytest.raises(SystemExit, match="1"):
        cli.main(["preflight", "--snapshot", str(snapshot), "--round", "1"])
    assert "Stage 0 snapshot manifest SHA-256 mismatch" in capsys.readouterr().err


def test_cli_round_guard_and_holdout_refusal_precede_input_access(capsys):
    with pytest.raises(SystemExit, match="1"):
        cli.main(["preflight", "--snapshot", "missing", "--round", "2"])
    assert "Round 2 requires a reviewed amendment and authorization" in capsys.readouterr().err
    with pytest.raises(SystemExit, match="1"):
        cli.main(["score-holdout", "--snapshot", "missing", "--approval", "missing", "--output", "missing"])
    assert "Holdout scoring is gated on ML6 and separate authorization" in capsys.readouterr().err


def test_cli_failed_attempt_retains_claim_and_refuses_second_claim(tmp_path, monkeypatch, capsys):
    snapshot = cli_fixture(tmp_path, monkeypatch)
    inputs, _ = example()
    monkeypatch.setattr(cli, "load_development_inputs", lambda _: inputs)

    def fail(*args, **kwargs):
        raise ValueError("injected failure")

    monkeypatch.setattr(cli, "run_development_predictions", fail)
    output = tmp_path / "runs/stage-1b/round-1"
    argv = ["evaluate-development", "--snapshot", str(snapshot), "--round", "1", "--output", str(output)]
    with pytest.raises(SystemExit, match="1"):
        cli.main(argv)
    assert "injected failure" in capsys.readouterr().err
    assert not output.exists()
    with pytest.raises(SystemExit, match="1"):
        cli.main(argv)
    assert "Development round 1 primary already claimed" in capsys.readouterr().err


def test_cli_atomic_reports_are_byte_identical_on_synthetic_replay(tmp_path, monkeypatch, capsys):
    snapshot = cli_fixture(tmp_path, monkeypatch)
    inputs, predictions = example()
    run = PredictionRun({(rule, barrier): predictions for rule in ("momentum_24h", "momentum_168h")
                         for barrier in BARRIERS}, {"phase_end_utc": PHASE_END.isoformat()})
    monkeypatch.setattr(cli, "load_development_inputs", lambda _: inputs)
    monkeypatch.setattr(cli, "run_development_predictions", lambda *args, **kwargs: run)
    primary = tmp_path / "runs/stage-1b/round-1"
    replay = tmp_path / "runs/stage-1b/round-1-replay"

    def argv(output):
        return ["evaluate-development", "--snapshot", str(snapshot), "--round", "1", "--output", str(output)]

    with pytest.raises(SystemExit, match="1"):
        cli.main(argv(replay))
    assert "Offline replay requires the completed primary report" in capsys.readouterr().err
    cli.main(argv(primary))
    cli.main(argv(replay))
    assert (primary / "development_evaluation.json").read_bytes() == (replay / "development_evaluation.json").read_bytes()
