# OKX Jev Trading Lab

## Research closed 2026-12-15

**Stage 1, Stage 1b and Stage 1c closed FAIL.** The holdout remains sealed and unscored.

[Stage 1b closeout](docs/stage-1b-closeout.md) | [Stage 1b spec](SPEC-meta-labeling.md) | [Stage 1 closeout](docs/stage-1-closeout.md) | [Stage 1b lessons learned](docs/lessons-learned.md#stage-1b-meta-labeling)

Research lab for a trading strategy on OKX USDT perpetual swaps (BTC-USDT-SWAP, ETH-USDT-SWAP). A CatBoost model predicts the trade direction. Jev (TypeSafe AI System One) is planned as a regime and news gate, never as the direction oracle. The project moves through staged gates, and no real money is at risk until every earlier gate passes.

See [IDEA.md](IDEA.md) for the motivation and evidence and [SPEC.md](SPEC.md) for the capability map. The module contracts are in the `SPEC-*.md` files.

## Stage outcomes

| Stage | What | Status |
|---|---|---|
| 0. Data | Production candles and realized funding for both swaps from 2022-03 to 2026-12, gap-checked, with an outage mask | **Passed** (snapshot `stage-0-first`) |
| 1. Model | CatBoost, purged walk-forward CV, net of costs, against buy-and-hold and a coin-flip baseline | **Failed** after 3 development rounds |
| 1b. Meta-labeling | Deterministic side with a CatBoost trade filter | **Failed** after 1 development round |
| 1c. Funding carry | Equal-notional long spot, short perpetual | **Failed**: R0 annualized 2.95% BTC / 2.62% ETH vs 5% hurdle |
| 2. Engine | NautilusTrader backtest of the Stage 1 strategy | Cancelled |
| 3. Demo | OKX demo trading, A/B test with and without the Jev gate | Cancelled |
| 4. Live | Small live allocation, with explicit approval only | Cancelled |

The development window ran from 2024-03-01 to 2025-09-01 UTC, exclusive of the end date.

- **Round 1 (`dm5-v1`):** 1h horizon, 12 features. The model shows real directional skill, but its gross edge is smaller than the 14 bp round-trip cost.
- **Round 2 (`DM6_ROUND_FAIL`):** 1h, 4h and 8h horizons across 5 confidence thresholds. No candidate reached a net profit factor of 1 on both swaps.
- **Round 3 (`DM7_ROUND_FAIL`):** 23 point-in-time features. The selected 8h cell at tau 0.55 missed all three gates on both swaps.

## Stage 1 gate

Over at least 12 months out of sample, and on each swap, the model must:

- reach a net profit factor above 1.2 after taker fees (5 bp per fill), slippage (2 bp per fill) and realized funding;
- beat funded buy-and-hold on net return per unit of maximum drawdown;
- beat the 95th percentile of a 1,000-seed coin-flip baseline with the same costs.

The holdout is scored at most once, and only after the development gates pass.

## Layout

```
src/okx_lab/
  market_data/          Stage 0: fetch, verify and snapshot candles, funding and instruments
  signal_dataset/       point-in-time features and cost-aware labels (schema v1: 12 features, v2: 23)
  direction_model/      CatBoost walk-forward training with purge and embargo, label-free holdout exports
  strategy_evaluation/  PnL engine, buy-and-hold and coin-flip benchmarks, candidate selection and gates
tests/                  pytest suite (synthetic fixtures; real-data checks opt in via OKX_DATASET_CHECKPOINT=1)
tasks/                  plan, todo list and review notes
task_state.md           running log of decisions and the next step
```

`data/` (market snapshots) and `runs/` (datasets, models and evaluations) are gitignored and rebuilt by the commands below. All builds are deterministic, and each artifact is reproduced byte for byte by an offline replay.

## Setup

Windows, Python 3.11:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev,model]"
.\.venv\Scripts\python.exe -m pytest -q
```

## Pipeline

Each module is a CLI (`python -m okx_lab.<module> --help`):

```powershell
python -m okx_lab.market_data fetch | verify | instruments   # Stage 0 snapshot (public, unsigned endpoints)
python -m okx_lab.signal_dataset build --snapshot ... --horizon-hours {1,4,8} --schema-version {1,2} --output ...
python -m okx_lab.direction_model preflight | run --dataset ... --output ...
python -m okx_lab.strategy_evaluation preflight | evaluate-development --snapshot ... --output ...
```

The exact arguments and pinned SHA-256 digests for each run are in the module specs.

## Safety rules

- No live trading code path exists until Stage 4 is explicitly approved. Every credentialed OKX client asserts demo mode before its first request.
- Historical data uses unsigned public endpoints only.
- API keys live only in `.env`, which is gitignored and never committed or logged. Demo and live keys use separate variable names (`OKX_DEMO_*` and `OKX_LIVE_*`).
- A deterministic risk firewall that the model and Jev cannot override: isolated margin, at most 3x leverage, a 3% margin buffer, daily loss and drawdown kill switches, and stale-data and API-error guards.
- Backtests never use news through Jev, because that would leak future information.

## License

Private research project. All rights reserved.
