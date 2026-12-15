# OKX Jev Trading Lab: three honest attempts to beat crypto futures

A research lab that tested three trading hypotheses on OKX BTC and ETH perpetual swaps, with every rule fixed before any result was seen. **All three failed.** This repo publishes the failures, the method and the code, because an honest negative result is more useful than another backtest that "makes 300%".

## Results

| Stage | Hypothesis | Best result | Gate | Verdict |
|---|---|---|---|---|
| 1 | CatBoost predicts direction at 1h, 4h and 8h (3 development rounds) | Gross profit factor about 1.15; best net profit factor 0.99 | Net PF above 1.2, beat buy-and-hold, beat 951 of 1,000 coin flips | **FAIL** |
| 1b | Meta-labeling: a momentum rule picks the side, CatBoost filters trades | ETH net PF 1.08 (+1,304 bp), beat 943 of 1,000 coin flips | Same, plus beat the rule alone | **FAIL** |
| 1c | Funding carry: long spot, short perpetual, delta neutral | 2.95% a year (BTC), 2.62% (ETH), max drawdown under 1.4% | Above 5% a year, drawdown under 10% | **FAIL** |

What the numbers say:

- **There is a small directional edge, and costs eat it.** The model beats chance before costs, but 14 bp per round trip (5 bp taker fee plus 2 bp slippage per side) wipes it out at every horizon tested.
- **A filter cannot rescue a losing base strategy.** Meta-labeling improved the rule in 14 of 24 cells, but the rules themselves lost money (net PF 0.65 to 0.81).
- **Funding carry works, but pays like a savings account.** It earned steady positive funding with tiny drawdowns, but after 38 bp per cycle and capital on both legs it returned under 3% a year, below a risk-free yield. Timing entries on funding levels did worse than staying in all the time.

Details: [Stage 1 closeout](docs/stage-1-closeout.md) | [Stage 1b closeout](docs/stage-1b-closeout.md) | [Funding carry spec](SPEC-funding-carry.md) | [Lessons learned](docs/lessons-learned.md)

## The method (the reusable part)

- **Predeclared everything.** Features, horizons, thresholds, costs, benchmarks, selection rule and gates were written into a spec and approved before any run. Each stage had a fixed budget of development rounds.
- **A sealed holdout.** Data from 2025-09-01 onward was never read by any stage. It remains available for exactly one future pre-registered hypothesis.
- **Purged walk-forward validation** with an embargo, never random K-fold on time series.
- **Honest costs.** Taker fees, slippage, realized funding at actual settlement times, and an outage mask (the December 2022 OKX halt).
- **Two baselines, same costs.** Funded buy-and-hold and 1,000 seeded coin flips (1,000 random-timing schedules for the carry).
- **Reproducible runs.** Every input snapshot is pinned by SHA-256, and every evaluation was replayed offline with byte-identical output.
- **Independent verification.** A separate reviewer recomputed every headline number from raw data with its own implementation before a verdict was recorded.

The code was written by an AI coding agent and checked by an AI reviewer through file-based handoff, with the human approving every spec and gate decision.

## Data window

| Use | Window (UTC) |
|---|---|
| Stage 0 snapshot | 2022-03-01 to 2026-12-05 |
| Stage 1 and 1b development | 2024-03-01 to 2025-09-01 (training from 2022-03) |
| Stage 1c development | 2022-03-01 to 2025-09-01 |
| Holdout (never read) | 2025-09-01 onward |

Instruments: BTC-USDT-SWAP and ETH-USDT-SWAP, plus BTC-USDT and ETH-USDT spot for the carry. Hourly candles and realized funding from OKX public endpoints.

## Original plan

The idea ([IDEA.md](IDEA.md)) was a CatBoost direction model with Jev (an AI decision API) used only as a regime and news gate, never as the direction oracle, moving through staged gates: data, model, NautilusTrader backtest, OKX demo A/B test, then a small live account. Stage 1 never passed, so the engine, demo and live stages were cancelled and no real money was ever at risk. [SPEC.md](SPEC.md) is the capability map; module contracts are in the `SPEC-*.md` files.

## Layout

```
src/okx_lab/
  market_data/          Stage 0: fetch, verify and snapshot candles, funding and instruments
  signal_dataset/       point-in-time features and cost-aware labels (schema v1: 12 features, v2: 23)
  direction_model/      CatBoost walk-forward training with purge and embargo
  strategy_evaluation/  PnL engine, buy-and-hold and coin-flip benchmarks, selection and gates
  meta_labeling/        Stage 1b: primary rules, barrier labels, CatBoost filter
  funding_carry/        Stage 1c: carry engine, random-timing baseline, selection and verdict
tests/                  pytest suite on synthetic fixtures (real-data checks opt in via OKX_DATASET_CHECKPOINT=1)
tasks/                  plan, todo list and review notes
task_state.md           running log of every decision
```

`data/` and `runs/` are not in the repo. Market data comes from OKX public endpoints; rebuild it with the commands below.

## Reproduce

Python 3.11:

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev,model]"     # .venv/bin/python on Linux/macOS
python -m pytest -q
```

Each module is a CLI (`python -m okx_lab.<module> --help`):

```bash
python -m okx_lab.market_data fetch | verify | instruments
python -m okx_lab.signal_dataset build --snapshot ... --horizon-hours {1,4,8} --schema-version {1,2} --output ...
python -m okx_lab.direction_model preflight | run --dataset ... --output ...
python -m okx_lab.strategy_evaluation preflight | evaluate-development --snapshot ... --output ...
python -m okx_lab.funding_carry preflight | evaluate-development --spot-snapshot ... --perpetual-snapshot ... --output ...
```

Exact arguments and pinned digests are in the module specs. A fresh fetch can differ from the pinned snapshot if OKX revises history, and `preflight` checks the pinned digests before any evaluation.

## Safety

No live trading code path exists. Historical data uses unsigned public endpoints only, and no exchange keys are needed to reproduce anything here.

## Disclaimer

Research only, not financial advice. Nothing here is a recommendation to trade.

## License

TODO: choose a license before making the repo public.
