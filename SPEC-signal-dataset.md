# Signal dataset, Stage 1 V1

**Approved on 2026-12-06; DM6 approved by Oguz (2026-12-07).** Build reproducible hourly datasets for CatBoost research on `BTC-USDT-SWAP` and `ETH-USDT-SWAP`. Provide point-in-time features and cost-aware direction labels with explicit availability and validity. The approved Stage 0 snapshot `stage-0-first` is the sole market-data input. [Capability map](SPEC.md) · [Stage 0 data contract](SPEC-market-data.md)

## Input and time contract

- Read the manifest, required checksummed candle and funding inputs, saved primary hourly REST candle pages, and hourly outage mask from `data/okx/snapshots/stage-0-first/`. Verify snapshot identity and input integrity before building. The source window is `[2022-03-01 00:00, 2026-12-05 19:00) UTC`. Build offline.
- Key each row by instrument and source candle open `bar_open_utc`. For the candle opened at `t`, set the decision time `decision_utc = t + 1h`. The candle becomes usable at its close. Every candle input has `close_time <= decision_utc`. Consumers order and split on decision time.
- Join the most recent realized funding rate with actual `settlement_time < decision_utc`, including documented delayed settlements. The scheduled time cannot establish availability. Before the first eligible event, the feature is null. At a decision exactly on settlement, use the prior eligible event, if any.
- One output row per instrument and source hour preserves warm-up, masked and terminal rows. Sort by `inst_id, bar_open_utc`. Put identifiers, timestamps, validity reasons and all label fields outside the model feature allowlist.

## Features

Allowlist the following in V1. All lags are exact UTC hour offsets. Each rolling calculation stays within its instrument.

| Feature | Definition at source bar `t` |
|---|---|
| `return_1h`, `return_4h`, `return_24h` | `close[t] / close[t-k] - 1` for `k = 1, 4, 24`. Require every bar from `t-k` through `t`. |
| `range_fraction_1h` | `(high[t] - low[t]) / close[t]`. |
| `realized_volatility_24h` | Population standard deviation of the 24 consecutive one-hour simple close returns ending at `t`. Require all 25 underlying bars. |
| `volume_ratio_24h` | Exchange-reported USDT volume at `t` divided by the arithmetic mean over `t-24` through `t-1`. |
| `range_ratio_24h` | `range_fraction_1h[t]` divided by its arithmetic mean over `t-24` through `t-1`. |
| `other_swap_return_1h`, `other_swap_return_24h` | The other swap's corresponding return at the exact same decision time. Null when that return's inputs are masked or missing. |
| `hour_of_day_utc`, `day_of_week_utc` | Decision time's UTC hour (0–23) and weekday (Monday = 0, Sunday = 6). |
| `last_realized_funding_rate` | Signed realized funding rate from the eligible event in the time contract. |

The candle Parquet contains contract counts. Read native REST `volCcyQuote` at zero-based index 7 from the saved response pages and join by exact instrument and bar open. Use confirmed rows whose OHLC matches the primary candle. Identical repeated values collapse. A missing or invalid quote value yields a null volume feature and a diagnostic, and conflicting confirmed observations fail validation. Genuine unmasked zero volume is valid. Both ratios require all 25 inputs and a positive denominator. A missing input or zero prior mean yields null. The current bar is excluded from both means. Feature calculation never uses contract counts, contract sizes, or multipliers. [OKX historical candle fields](https://www.okx.com/docs-v5/en/#order-book-trading-market-data-get-candlesticks-history)

A masked source hour nulls all features on its row. Any feature whose declared lookback touches a masked or unavailable bar is null. An unmasked single-bar feature can resume immediately on its first eligible bar. The peer return uses the peer's own mask and lookback, with an exact timestamp match. Never carry a peer return across a missing decision. A masked peer leaves unrelated features on the unmasked swap available. Settlement history is an event series, so carrying forward the most recent eligible realized rate on an unmasked row follows the as-of rule.

## Labels and fixed costs

Accept a positive whole-hour `horizon_hours` parameter. Fix the first research run (`dm5-v1`) at **1 hour**. **DM6 approved by Oguz (2026-12-07):** evaluate `horizon_hours` in **`{1, 4, 8}`** (`H in {1h, 4h, 8h}`). Keep the approved V1 1-hour dataset directory (`runs/stage-1/signal-dataset/`, manifest SHA-256 `66b6db4b4b30a0f369bd009b858cf6d2cdd86c09db421d0411db1c9238802f86`, Parquet SHA-256 `42593c9460587f3d8e5e4ed4abd12e5316589d796d0b6f6ebf63c99458bfeb69`) frozen and unmodified; prove by offline build into a separate path that `horizon_hours = 1` reproduces that V1 Parquet byte-for-byte. Publish `horizon_hours = 4` and `horizon_hours = 8` as separate versioned dataset artifacts (`runs/stage-1/signal-dataset-4h/` and `runs/stage-1/signal-dataset-8h/`) with the identical 12-feature allowlist, point-in-time feature rules, row grid, schema version 1, and `+-14 bp` round-trip cost band. For a source bar at `t` and horizon `H`, use `close[t]` as the entry reference (known at `decision_utc = t + 1h`) and `close[t+H]` as the exit reference (known at `t + 1h + H`). Record `label_end_utc = decision_utc + H`, the last time required for this label. Because downstream walk-forward training enforces `decision_utc < S` and `label_end_utc < S - 24h` at each fold start `S`, the latest eligible training row on the hourly grid has `label_end_utc <= S - 25h` and `decision_utc <= S - 25h - H`, preserving zero forward-label leakage into `[S, fold_end)` and a full 24-hour embargo ahead of the maximum 24-hour feature lookback at `S` for all `H <= 8h`. These are hourly reference prices for a target. Execution and funding cash flows belong to strategy evaluation.

Freeze **5 bp taker fee per fill** and **2 bp adverse slippage per fill** for both swaps in the dataset configuration before inspecting label statistics. The full round-trip cost is `2 × (5 + 2) = 14 bp`. Funding is deliberately excluded from the label. Strategy evaluation applies realized funding cash flows alongside fees and slippage. Apply the same fee and slippage assumptions to the strategy and benchmark fills. Cost changes require spec review and an explicit dataset configuration version. [OKX perpetual fee example](https://www.okx.com/help/trading-fee-rules-faq)

For valid positive reference prices let `r = exit_close / entry_close - 1`. Classify as `long` for `r > 0.0014`, `short` for `r < -0.0014`, and `no_trade` for `-0.0014 <= r <= 0.0014`. Compare Decimal prices by cross-multiplication to preserve exact boundary behavior.

Set the label and forward return to null whenever the source candle or any of the next `H` candles is masked, missing or beyond the frozen window. Check every bar in the horizon (`bar_open_utc + k * 1h` for `k = 0, 1, ..., H`). **DM6 approved by Oguz (2026-12-07):** this rule generalizes the `2022-12-18 07:00 UTC` pre-halt nulling to all `H in {1h, 4h, 8h}`: because hours `[2022-12-18 08:00, 19:00) UTC` are masked, every pre-halt source bar `t` in `[2022-12-18 08:00 - H, 2022-12-18 08:00) UTC` (that is, `07:00` for `1h`, `04:00..07:00` for `4h`, and `00:00..07:00` for `8h`, in addition to the 11 masked source bars `08:00..18:00` themselves) receives `label_status = "masked"` and null `label` and `forward_return`, while terminal rows in the last `H` source hours of the snapshot receive `label_status = "window_end"`. Each row's features still depend solely on their own backward input windows. Keep a label status in `{"valid", "masked", "missing_input", "window_end"}`. Only valid labels can enter training. `no_trade` is a valid class.

## Output and verification

Write a versioned Parquet dataset and a companion manifest with input snapshot ID and file hashes, outage digest, feature allowlist and lookbacks, horizon, label rule and cost assumptions, dataset schema version, and label end-time convention. Record input defects and null reasons for inspection after spec approval. With the same snapshot and configuration, the logical rows, ordering and provenance must reproduce.

Use Python 3.11, the repository's PyArrow Parquet support and pytest. Use typed code, explicit UTC-aware timestamps, and names that identify currency and horizon. Keep label classification separate from storage. For example, the positive label condition is `exit_close > entry_close * Decimal("1.0014")`, evaluated only after the horizon passes validity checks.

Proposed source is `src/okx_lab/signal_dataset/`, with tests in `tests/signal_dataset/` and local outputs under `runs/stage-1/signal-dataset/`. These commands define the proposed interface for later implementation.

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest -q tests/signal_dataset
.\.venv\Scripts\python.exe -m okx_lab.signal_dataset build --snapshot data/okx/snapshots/stage-0-first --horizon-hours 1 --output runs/stage-1/signal-dataset
# DM6 approved by Oguz (2026-12-07): 1h byte-reproducibility check plus 4h and 8h builds
.\.venv\Scripts\python.exe -m okx_lab.signal_dataset build --snapshot data/okx/snapshots/stage-0-first --horizon-hours 1 --output runs/stage-1/signal-dataset-1h-verify
.\.venv\Scripts\python.exe -m okx_lab.signal_dataset build --snapshot data/okx/snapshots/stage-0-first --horizon-hours 4 --output runs/stage-1/signal-dataset-4h
.\.venv\Scripts\python.exe -m okx_lab.signal_dataset build --snapshot data/okx/snapshots/stage-0-first --horizon-hours 8 --output runs/stage-1/signal-dataset-8h
```

Acceptance checks

- Synthetic fixtures show a bar available exactly at close and a funding settlement eligible only at the next decision strictly after its actual timestamp. Changing any candle or funding event unavailable at a decision leaves that decision's features unchanged.
- Test both exact 14 bp boundaries, returns immediately outside them, and one-, four- and eight-hour timestamp alignment (**DM6 approved by Oguz (2026-12-07)**). Changing a post-decision price may change a label while keeping that decision's features identical.
- Test both swaps' pre-halt outage labels across `1h`, `4h` and `8h` (including `2022-12-18 07:00 UTC` for `1h`, `04:00..07:00 UTC` for `4h`, and `00:00..07:00 UTC` for `8h`), masked intermediate bars under four- and eight-hour horizons, feature nulls after the halt when their lookbacks still intersect it, and terminal `window_end` rows (`1`, `4` and `8` per swap respectively) (**DM6 approved by Oguz (2026-12-07)**). Distinguish a null from a valid `no_trade`.
- Test exact peer alignment in both directions, including an unmasked destination with a masked or missing peer input. Test each ratio against the preceding 24 hours, including a zero denominator and a missing input. Test UTC weekday rollover at decision time.
- Test quote-volume extraction, matching and missing values. Changing contract counts or historical terms leaves the volume feature unchanged. OI and order-book fields are absent from the model feature allowlist.
- Build twice offline with the approved snapshot for each approved horizon `H in {1, 4, 8}` and compare logical Parquet rows and provenance, and prove that a fresh `H = 1` build matches the frozen V1 `dataset.parquet` SHA-256 (`42593c9460587f3d8e5e4ed4abd12e5316589d796d0b6f6ebf63c99458bfeb69`) byte-for-byte (**DM6 approved by Oguz (2026-12-07)**). Check that every trainable row has an explicit label end time suitable for `label_end_utc < S - 24h` purging and that missing labels remain in the dataset as nulls.

## Boundaries and review

- **Always** preserve the frozen source and the frozen V1 1-hour dataset (`runs/stage-1/signal-dataset/`), apply exact per-instrument time alignment, and record cost, horizon and feature configuration.
- **Ask first** before changing source data, label costs, the feature allowlist, or adding any horizon outside the approved `{1h, 4h, 8h}` set (**DM6 approved by Oguz (2026-12-07)**).
- **Excluded from V1** are OI (`oi_feature_eligible=false`), order-book data, market cap and BTC dominance, Jev and external feeds. Training, backtesting, and account-connected operations are outside this module.
