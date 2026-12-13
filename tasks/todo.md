# Project tasks

Stage 1b closed as FAIL on 2026-12-11 after Round 1. The holdout remains sealed and unscored. See the [Stage 1b closeout](../docs/stage-1b-closeout.md).

## Prior project stop on 2026-12-11

Oguz stopped the project after `Stage 1 FAIL (development budget 3/3 exhausted)`. Holdout scoring and Stages 2 to 4 are cancelled. See [lessons learned](../docs/lessons-learned.md).

## Stage 0 tasks

The following tasks implement the approved `market-data` module. Run commands in PowerShell from the repository root. After creating the Python 3.11 venv, set `$stagePython = '.\.venv\Scripts\python.exe'`. Proposed source paths below are relative to `src/okx_lab/market_data/`, and test filenames to `tests/market_data/`. [Stage 0 plan](plan.md) | [Acceptance contract](../SPEC-market-data.md)

- [x] V1 capability map and revised Stage 0 spec approved.
- [x] Add and run the opt-in public route comparison. Three closed BTC swap candles differed between flag 0 and flag 1 on 2026-12-04 UTC. [Observation](../scripts/observe_candle_routes.py)

### 1. Capture production instrument metadata

- [x] Establish the Python package and the `fetch` CLI entry point. With a request-capturing fixture, fetch both instrument definitions and persist raw responses, retrieval times and hashes under one snapshot ID. Retain all five requested fields and the contract value currency. Assert unsigned requests and production flag 0 throughout the acquisition path.
- **Depends on** none. **Files** `pyproject.toml`, `__main__.py`, `sources.py`, `instruments.py`, `test_instruments.py`.
- **Verify** with `& $stagePython -m pip install -e ".[dev]"` and `& $stagePython -m pytest -q tests/market_data/test_instruments.py`. Inspect both saved responses and the captured request headers.

### 2. Resolve historical contract terms

- [x] Record instrument-specific official notices, observations and effective times for changes to `ctVal`, `ctMult`, `tickSz`, `lotSz` and `listTime`. Query terms on either side of a known change. Preserve an uncertain interval when snapshots only bound it. Surface any required normalization that depends on unknown terms.
- **Depends on** 1. **Files** `instruments.py`, `test_contract_changes.py`, dated contract-change fixture.
- **Verify** with `& $stagePython -m pytest -q tests/market_data/test_contract_changes.py`. Check an effective change, an unconfirmed announcement and a historical period for which only today's terms are known.

### 3. Discover source limits and archive files

- [x] Inventory both instruments through production REST and official file listings. Probe hourly candles around the earliest funding files and funding/OI immediately inside and outside their retained windows. Save query parameters, statuses, page counts, dates, archive names and fallback outcomes. Preserve a provisional source boundary when evidence is inconclusive.
- **Depends on** 1. **Files** `sources.py`, `discovery.py`, `test_discovery.py`, REST and catalog fixtures.
- **Verify** with `& $stagePython -m pytest -q tests/market_data/test_discovery.py`. Exercise older-record cursors, repeated pages, three total attempts with one- and two-second backoffs on rate limits and transient failures, retry exhaustion, empty responses, monthly family listings and an error at a proposed boundary.

**Checkpoint after 1 to 3 approved (2026-12-05).** Replayed the fixture suite and inspected both instruments at March 2022 and December 2026. The measured source bounds and reproduction commands are in [the plan](plan.md#checkpoint-after-tasks-1-to-3-approved-2026-12-05). Approved plan changes: Task 5 moved to the backlog (native REST 1H candles reach December 2019, earlier than any funding coverage); Task 6 runs before Task 4 because funding archives set the window start; REST funding beyond the documented three-month retention is cross-check overlap only; Task 4 uses native REST 1H bars as primary and archive minutes from July 2023 as overlap cross-check only.

### 6. Reconcile realized funding and its schedule

- [x] Verify September 2021 to February 2022 funding files contain `BTC-USDT-SWAP` and `ETH-USDT-SWAP` rows and inspect early continuity. Join paginated REST (`realizedRate`, `fundingTime`) and official funding files (`funding_rate`, `funding_time`) on instrument and settlement slot. Treat REST funding returned beyond the documented three-calendar-month retention window as cross-check overlap only. Validate signed `Decimal` rate agreement in the overlap, reject forecast-only rows, and check the settlement schedule across window boundaries and any interval change. Surface missing or delayed settlements and conflicting rates with source evidence.
- **Depends on** 3. **Files** `funding.py`, `test_funding.py`, funding REST and archive fixtures.
- **Verify** with `& $stagePython -m pytest -q tests/market_data/test_funding.py`. Cover negative, zero, scientific-notation, forecast-only and missing rates, a dated interval change, sub-minute execution timestamp offsets, REST rows beyond three-month retention as cross-check only, and identical and conflicting overlaps.

**Checkpoint after 6 (funding) approved (2026-12-05).** Verified all 60 monthly funding archives and 283 paginated REST settlements per swap, with identical SHA-256 offline replay in `runs/stage-0/funding-review.json` and `runs/stage-0/funding-replay.json`. Approved decisions: use `2022-03-01T00:00:00Z` as the window start (first complete archive month, keeping 2022 LUNA and FTX regimes); record the `2022-12-18T18:54:00Z` settlement at its actual time under a documented OKX Alibaba Cloud HK outage schedule exception (valid realized event, zero outage budget consumed); add the Dec 18, 2022 trading interruption to Task 8's outage list with duration measured from Task 4 candle data. Detailed findings and reproduction commands are in [the plan](plan.md#checkpoint-after-task-6-funding-approved-2026-12-05).

### 4. Validate hourly candles and cross-check overlap minutes

- [x] Normalize confirmed production REST 1H bars from `2022-03-01T00:00:00Z` as the primary candle source. Cross-check complete 60-minute archive hours (from July 2023 onward) in matching contract units over the overlap only; retain partial-hour and missing-minute diagnostics without failing the Stage 0 gate on missing archive minutes. Collapse equal overlaps, surface OHLCV disagreements on complete cross-check hours, and measure the December 18, 2022 trading interruption duration from the candle data for Task 8.
- **Depends on** 2, 3, 6. **Files** `candles.py`, `test_candles.py`, candle REST and minute-file fixtures.
- **Verify** with `& $stagePython -m pytest -q tests/market_data/test_candles.py`. Include incomplete REST bars, leap day, conflicting complete overlap hours, and missing archive minutes recorded as non-blocking cross-check diagnostics.

**Checkpoint after 4 approved (2026-12-05).** All `market_data` tests pass; real REST 1H acquisition (`41,777/41,777` hours/swap) and 41-month archive overlap cross-check (`runs/stage-0/candles-review.json`, identical SHA-256 offline replay in `runs/stage-0/candles-replay.json`) are recorded in [the plan](plan.md#checkpoint-after-task-4-candles-approved-2026-12-05). Approved decisions (2026-12-05): raised the continuous outage cap from 6h (an unmeasured placeholder) to 12h while keeping the 24h total cap, as the sole incident in the window (Dec 18, 2022 Alibaba Cloud HK outage, OKX-acknowledged) measured 611 minutes (`10h 11m`) merged; on archive cross-checks, any OHLC mismatch is an error, volume difference `<= 0.01%` with exact OHLC is a logged warning (covering both single-hour discrepancies found), and `> 0.01%` is an error; carried forward nulling of labels/lookbacks touching masked hours (incl. `2022-12-18T07:00:00Z`) to `signal-dataset` and halt exit blocking to `strategy-evaluation`.

### 7. Determine optional OI eligibility

- [x] Normalize contract-level hourly OI from REST, check official archive availability and calculate coverage for each instrument. Expose an eligibility decision for any supplied common window. Short or unavailable OI disables the feature across both instruments.
- **Depends on** 3. **Files** `open_interest.py`, `test_open_interest.py`, OI fixture.
- **Verify** with `& $stagePython -m pytest -q tests/market_data/test_open_interest.py`. Confirm a short history on either swap drops OI while retaining the required-series interval.

### 8. Publish evidenced outage intervals and the hourly mask

- [x] Define the versioned outage list with UTC dates, instruments, affected activity and evidence references, including the December 18, 2022 Alibaba Cloud HK trading interruption measured in Task 4 (`[2022-12-18T08:40:00Z, 2022-12-18T18:50:00Z)` BTC, `[2022-12-18T08:39:00Z, 2022-12-18T18:50:00Z)` ETH; 611 minutes / `10h 11m` merged). Validate scope and merge intervals for the **24-hour total** and **12-hour continuous** limits (dated decision 2026-12-05: 6h was an unmeasured placeholder; binding guards are external OKX evidence plus minute-measured duration per interval). Preserve minute-level defects and publish per-instrument hourly availability for downstream null features and labels.
- **Depends on** 3, 4. **Files** `outages.py`, `test_outages.py`, outage list and minute-gap fixture.
- **Verify** with `& $stagePython -m pytest -q tests/market_data/test_outages.py`. Test exact limits (`12h` continuous and `24h` total passing), a one-minute overrun for each limit (`12h + 1m` continuous and `24h + 1m` total failing), shared outages, an outage on only one swap, an uncovered minute in an already masked hour, and trading downtime during a funding settlement. A consumer fixture must null lookback features and forward labels touching masked hours (including `2022-12-18T07:00:00Z`) and distinguish a null label from a no-trade label.

**Checkpoint after 7 and 8 approved (2026-12-05).** All `market_data` tests pass. Confirmed `oi_feature_eligible = false` (`1,439/41,777` hours per swap in `runs/stage-0/oi-review.json`, identical SHA-256 offline replay in `runs/stage-0/oi-replay.json`) without shortening the `[2022-03-01T00:00:00Z, 2026-12-05T17:00:00Z)` common window; verified that the hourly mask (`runs/stage-0/outages-review.json`, `611m` merged distinct outage duration vs. `11` distinct masked UTC hours / `22` instrument-hour rows) cannot excuse unlisted missing minutes, and separated `outage_list_canonical_sha256` from `outages_file_sha256`. Details and commands are in [the plan](plan.md#checkpoint-after-tasks-7-and-8-approved-2026-12-05).

### 9. Assemble a reproducible snapshot

- [x] Complete `fetch --window longest-common`. Freeze the as-of time and acquisition inputs, assemble all series and evidence, verify checksums and publish the snapshot atomically. Interrupt and resume an acquisition, preserving its identity and any previously validated snapshot.
- **Depends on** 4, 6, 7, 8. **Files** `__main__.py`, `snapshot.py`, `test_snapshot.py`, acquisition fixture.
- **Verify** with `& $stagePython -m pytest -q tests/market_data/test_snapshot.py`. Repeated inputs must produce the same normalized rows, provenance and window. A failed replacement must leave prior evidence readable.

### 10. Produce the offline Stage 0 verdict

- [x] From the named snapshot, determine the longest common required-series interval and write the coverage JSON. Account separately for observed rows, known outages, unexplained gaps, conflicts, source limits, historical terms and optional OI. Return zero only for a passing gate.
- **Depends on** 9. **Files** `__main__.py`, `coverage.py`, `test_coverage.py`, multi-year boundary fixtures.
- **Verify** with `& $stagePython -m pytest -q tests/market_data/test_coverage.py`. Test a span longer than three years, an exact three-calendar-year span crossing leap day, one hour short, different instrument starts, and a long history with an internal defect. Offline reruns of the same snapshot must agree.

### 11. Measure the actual Stage 0 outcome

- [x] Run the offline suite, acquire the longest available history and verify the named snapshot offline. Record the interval, evidence paths, OI eligibility, outage totals, contract changes and pass/fail in `task_state.md`. A failure includes its affected instrument, series, dates and reason.
- **Depends on** 10. **Files** `task_state.md` and generated local outputs under `data/okx/` and `runs/stage-0/`.
- **Verify** using the following commands. Compare the two reports' snapshot ID, bounds, counts and verdict.

```powershell
& $stagePython -m pytest -q tests/market_data
& $stagePython -m okx_lab.market_data fetch --window longest-common --snapshot stage-0-first --store data/okx
& $stagePython -m okx_lab.market_data verify --snapshot stage-0-first --store data/okx --report runs/stage-0/coverage.json
& $stagePython -m okx_lab.market_data verify --snapshot stage-0-first --store data/okx --report runs/stage-0/replay.json
```

**Stage checkpoint.** Advance to Stage 1 only on a recorded real-data pass.

## Project backlog

- **Cancelled.** Reconstruct early candles from official tick-trade archives if a future stage needs pre-December-2019 swap bars (dropped from Stage 0 Task 5; native REST 1H candles reach December 2019, earlier than any funding coverage).
- **Cancelled.** Derive the project-wide requirements document from approved module specs.
- [x] Plan Stage 1 after the Stage 0 gate and the relevant module spec approvals.
- **Cancelled.** Implement subsequent stages in verified slices under their respective gates. Stage 2 (NautilusTrader backtest), Stage 3 (OKX demo A/B) and Stage 4 (live allocation) will not start.

## Stage 1 signal dataset tasks

These tasks are approved. Use `$stagePython = '.\.venv\Scripts\python.exe'` from the repository root. Proposed modules live in `src/okx_lab/signal_dataset/` and tests in `tests/signal_dataset/`. Run the suite after every task and keep one local commit per completed task.

### SD1. Load the frozen snapshot

- [x] Validate the manifest identity and required checksums for `stage-0-first`. Establish one UTC-grid row per swap and source hour with its decision time, mask and raw quote-volume provenance.
- [x] Join confirmed REST `volCcyQuote` by exact instrument and hour after matching OHLC. Exercise equal duplicates, conflicting observations, invalid or missing values, and genuine zero. Prove independence from contract counts and terms.
- **Depends on** accepted Stage 0. **Files** `inputs.py`, `test_inputs.py`. **Verify** with `& $stagePython -m pytest -q tests/signal_dataset/test_inputs.py`.

### SD2. Build same-swap features

- [x] Compute the approved returns, range, volatility, volume ratio, range ratio and realized funding feature. Both ratios use the previous 24 hours as their denominator. Test zero and missing denominators, calendar-hour gaps, warm-up, and a lookback still crossing the halt.
- [x] Prove close-time eligibility, strict actual-settlement eligibility including delayed funding, and invariance under changes to inputs unavailable at the decision.
- **Depends on** SD1. **Files** `features.py`, `test_features.py`. **Verify** with `& $stagePython -m pytest -q tests/signal_dataset/test_features.py`.

### SD3. Add exact peer alignment and UTC calendar features

- [x] Join peer one- and 24-hour returns at the same decision time in both directions. Test an unmasked destination whose peer has a masked intermediate bar or missing hour. Confirm only the affected peer features become null and a masked destination nulls its entire feature row.
- [x] Compute hour and weekday from decision time and test UTC midnight and Sunday-to-Monday rollover. Assert the exact approved feature allowlist.
- **Depends on** SD2. **Files** `features.py`, `test_alignment.py`. **Verify** with `& $stagePython -m pytest -q tests/signal_dataset/test_alignment.py`.

### SD4. Produce cost-aware labels

- [x] Freeze 5 bp taker fee and 2 bp adverse slippage per fill in versioned configuration. Test exact +/-0.0014 returns as `no_trade` and nearest fixture returns just inside and outside both boundaries. Funding cash flows belong to strategy evaluation.
- [x] Validate one- and four-hour horizons, decision and label-end times, both swaps' 07:00 UTC outage labels, masked intermediate hours, missing inputs and terminal nulls. Test that a future price change can alter the label without altering features.
- **Depends on** SD1. **Files** `labels.py`, `test_labels.py`. **Verify** with `& $stagePython -m pytest -q tests/signal_dataset/test_labels.py`.

**Combined checkpoint after SD1-SD4.** Review input provenance, feature windows, peer nulls, the strict funding cutoff and the exact +/-14 bp boundaries. Approved.

### SD5. Publish and reproduce the one-hour dataset

- [x] Implement the offline build CLI. Write versioned Parquet and a manifest with provenance, hashes, allowlist, cost configuration, lookbacks, label-end semantics and null reasons. Preserve all grid rows and enforce stable ordering.
- [x] Build twice from the frozen input. Compare logical rows and manifests, inspect both outage labels and confirm expected trainable-row validity. Record the results for dataset review.
- [x] Check every real-build join and manually verify both halt rows and one ordinary row. Compare full versus truncated features at 200 randomly sampled decisions plus five incident decisions on both swaps.
- **Depends on** SD3 and SD4. **Files** `__main__.py`, `dataset.py`, `test_dataset.py`. **Verify** using the commands below.

```powershell
& $stagePython -m pytest -q
& $stagePython -m okx_lab.signal_dataset build --snapshot data/okx/snapshots/stage-0-first --horizon-hours 1 --output runs/stage-1/signal-dataset
& $stagePython -m okx_lab.signal_dataset build --snapshot data/okx/snapshots/stage-0-first --horizon-hours 1 --output runs/stage-1/signal-dataset-replay
```

**Dataset checkpoint.** Review the one-hour dataset and replay together with per-swap label class counts and valid, masked, missing and window-end counts. These counts are informational. The approved fee and slippage configuration stays frozen.

## Stage 1 direction-model tasks

These tasks are approved. Use `$stagePython = '.\.venv\Scripts\python.exe'` from the repository root. Run the suite after each task and keep one local commit per completed task.

### DM1. Validate source and construct purged folds

- [x] Verify the fixed JSON and Parquet hashes against the approved dataset. Validate feature order, UTC timestamps, keys and label alignment before exposing rows to the model.
- [x] Create 18 development and 16 holdout calendar folds, with the last fold bounded by the snapshot. Exercise the expanding first fit, both phase boundaries and exact equality at the strict purge cutoff.
- **Depends on** approved dataset. **Files** `inputs.py`, `splits.py`, `test_model_inputs.py`, `test_splits.py` under the direction-model source and test directories. **Verify** with `& $stagePython -m pytest -q tests/direction_model/test_model_inputs.py tests/direction_model/test_splits.py`.

### DM2. Fit and predict from the fixed training configuration

- [x] Run one CPU CatBoost fit per swap-month using depth 4, 300 iterations, learning rate 0.03, L2 regularization 10, and the other pinned parameters. Validate deterministic probability arrays and explicit class-column mapping on fixtures.
- [x] Record configured and resolved parameters, version, seed, fold coverage, purge counts, distinct configurations attempted, and fit success and failure counts.
- **Depends on** DM1. **Files** `model.py`, `test_model.py`. **Verify** with `& $stagePython -m pytest -q tests/direction_model/test_model.py`.

### DM3. Compute provisional decisions and development diagnostics

- [x] Test the inclusive provisional 0.45 rule, ties, direction classes, no-trade argmax and unavailable candles. Labels and label status cannot influence decisions.
- [x] Score development at the provisional threshold. Verify log loss against the smoothed training-frequency baseline, scored-trade hit rate and empty denominators. Record the informational development sweep separately.
- [x] Instrument the scoring entry point to fail if passed holdout rows. DM4 verifies the complete model export emits zero holdout metrics.
- **Depends on** DM2. **Files** `decisions.py`, `diagnostics.py`, `test_diagnostics.py`. **Verify** with `& $stagePython -m pytest -q tests/direction_model/test_diagnostics.py`.

### DM4. Publish complete predictions and verify reruns

- [x] Implement `preflight` and `run`. Atomically publish predictions, manifest and development diagnostics on success. Test both periods' complete row coverage, stable ordering and digest verification. Assert the holdout export schema contains no label, label_status or forward_return columns.
- [x] Inject a failed or interrupted model run and replay the same fixture successfully. Ensure incomplete output cannot be mistaken for a complete run, and completed artifacts remain intact.
- **Depends on** DM3. **Files** `__main__.py`, `run.py`, `test_run.py`. **Verify** with `& $stagePython -m pytest -q tests/direction_model`.

**Implementation checkpoint.** Synthetic exports passed checksum and replay checks. The holdout schema contains only prediction keys, timestamps, probabilities and decisions. Diagnostics score development only. An interrupted run was successfully replayed. Review before DM5.

### DM5. Generate the prediction artifact and review development

- [x] Verify the committed strategy-evaluation protocol fixes the tau grid, selection criterion, trade counting convention, tie-break rule, 200-per-swap minimum and INCONCLUSIVE outcome. Record its commit hash in the run manifest before training. Run preflight and the approved model configuration. Confirm the prediction artifact covers both periods, is hashed, and reports development diagnostics only.
- **Depends on** DM4 and the predeclared selection protocol. **Verify** with the commands below.

```powershell
& $stagePython -m pytest -q
& $stagePython -m okx_lab.direction_model preflight --dataset runs/stage-1/signal-dataset
& $stagePython -m okx_lab.direction_model run --dataset runs/stage-1/signal-dataset --output runs/stage-1/direction-model
```

**Development checkpoint (`dm5-v1`, 2026-12-07).** Procedure PASS, economics FAIL ([DM5 review](dm5-review.md)). Commit `68c8d11` is tagged `dm5-v1`; `tau = 0.50` is not frozen for holdout, and holdout remains unscored (development round 1 of 3 used).

## Stage 1 DM6 tasks (`DM6 approved by Oguz (2026-12-07)`)

**DM6 approved by Oguz (2026-12-07).** Implement in thin verified slices. Use `$stagePython = '.\.venv\Scripts\python.exe'` from the repository root, write tests before implementation logic in each slice, run `& $stagePython -m pytest -q` after every slice, and keep one local commit per completed slice. Never modify `runs/stage-1/signal-dataset/` or `runs/stage-1/direction-model*` (`dm5-v1`), and never read or join holdout outcomes during DM6.

### DM6.1. Multi-horizon signal datasets (`1h`, `4h`, `8h`) and `1h` byte-for-byte proof

- [x] Add tests first in `tests/signal_dataset/test_labels.py` and `tests/signal_dataset/test_dataset.py` covering `horizon_hours in {1, 4, 8}`, `label_end_utc = decision_utc + H`, generalized outage-mask propagation across all `H` forward hours (verifying `2022-12-18` pre-halt source bars `07:00Z` for `1h`, `04:00..07:00Z` for `4h`, `00:00..07:00Z` for `8h`, plus masked intermediate hours), `window_end` terminal counts (`1`, `4`, `8` per swap), feature invariance across horizons, approved-horizon validation, and socket-level network blocking during dataset publication.
- [x] Run a network-blocked `horizon_hours = 1` verification build to `runs/stage-1/signal-dataset-1h-verify` and prove its `dataset.parquet` SHA-256 matches the frozen V1 `runs/stage-1/signal-dataset/dataset.parquet` (`42593c9460587f3d8e5e4ed4abd12e5316589d796d0b6f6ebf63c99458bfeb69`) byte-for-byte without touching `runs/stage-1/signal-dataset/`.
- [x] Build and offline-replay `horizon_hours = 4` (`runs/stage-1/signal-dataset-4h`, `runs/stage-1/signal-dataset-4h-replay`) and `horizon_hours = 8` (`runs/stage-1/signal-dataset-8h`, `runs/stage-1/signal-dataset-8h-replay`) network-blocked from `data/okx/snapshots/stage-0-first`, confirming byte-identical Parquet and manifest digests per horizon.
- **Depends on** approved DM6 specs. **Files** `src/okx_lab/signal_dataset/dataset.py`, `src/okx_lab/signal_dataset/__main__.py`, `tests/signal_dataset/test_labels.py`, `tests/signal_dataset/test_dataset.py`. **Verify** with `& $stagePython -m pytest -q tests/signal_dataset` and the offline `build` commands in [SPEC-signal-dataset.md](../SPEC-signal-dataset.md).

**Checkpoint after DM6.1.** Review development-window class shares and structural status counts (`valid`, `masked`, `missing_input`, `window_end`) without reporting holdout-period label counts, confirm the `1h` byte-for-byte match, and approve the pinned `4h` and `8h` manifest and Parquet SHA-256 hashes before DM6.2.

### DM6.2. Multi-horizon direction-model registry, `H <= 8h` purge tests and `4h`/`8h` runs

- [x] Write tests first in `tests/direction_model/test_model_inputs.py`, `tests/direction_model/test_splits.py`, `tests/direction_model/test_diagnostics.py` and `tests/direction_model/test_run.py` covering the pinned 3-horizon (`{1h, 4h, 8h}`) dataset/manifest SHA-256 registry, rejection of unapproved horizons or tampered digests, `label_end_utc == decision_utc + H` alignment, strict purge `label_end_utc < S - 24h` for `H in {1, 4, 8}` (confirming `25`, `28` and `32` purged rows on unmasked folds and 24h lookback embargo preservation), `label_end_utc > 2025-09-01 00:00 UTC` development-diagnostics boundary exclusion (`0`, `3`, `7` rows per swap), and label-free `holdout.parquet` schemas.
- [x] Update `src/okx_lab/direction_model/inputs.py`, `diagnostics.py` and `__main__.py` to validate against the approved 3-horizon registry, enforce socket-level network blocking, exclude boundary rows crossing `2025-09-01 00:00 UTC` from development diagnostics, and record `horizon_hours` and the pinned DM6 `SPEC-strategy-evaluation.md` commit (`bc57ca0804dbd4d87b4f0105a864b01227e46aaa`) in each run manifest while keeping all CatBoost parameters, folds, split dates, seed (`20261206`) and `tau` grid unchanged.
- [x] Run `preflight` on all three approved datasets (`1h`, `4h`, `8h`), verify the intact `dm5-v1` `1h` export (`runs/stage-1/direction-model/`), and run `okx_lab.direction_model run` plus one offline replay each for `4h` (`runs/stage-1/direction-model-4h`, `direction-model-4h-replay`) and `8h` (`runs/stage-1/direction-model-8h`, `direction-model-8h-replay`), confirming byte-identical primary/replay digests, `68/68` completed fits per horizon (`3` configurations, `204` total fits across `{1h, 4h, 8h}`) and development-only classification diagnostics.
- **Depends on** approved DM6.1 checkpoint. **Files** `src/okx_lab/direction_model/inputs.py`, `run.py`, `__main__.py`, `tests/direction_model/test_model_inputs.py`, `test_splits.py`, `test_run.py`. **Verify** with `& $stagePython -m pytest -q tests/direction_model` and the `preflight` / `run` commands in [SPEC-direction-model.md](../SPEC-direction-model.md).

**Checkpoint after DM6.2.** Verify all three horizon run manifests, Parquet SHA-256 digests, fit counts (`68/68` each), purge counts and label-free holdout schemas before running DM6.5.

### DM6.3. Strategy-evaluation PnL engine and holdout refusal guard

- [x] Write tests first in `tests/strategy_evaluation/test_engine.py` and `test_metrics.py` covering:
  - Non-overlapping `H`-hour positions per swap (signals ignored while `decision_utc < actual_exit_utc`, no stacking, no reversal, no early exit, back-to-back entry permitted at `decision_utc == actual_exit_utc`, and `horizon_exceeds_phase_end` skip when `decision_utc + H > phase_end_utc` so development never reads at or past `2025-09-01T00:00:00Z`);
  - Fixed `1x` unit-notional bp math with `5 bp` taker fee + `2 bp` adverse slippage per fill (`7 bp` per fill, `14 bp` round trip) and actual-time realized funding attribution on `(entry_utc, actual_exit_utc]` (testing exclusion at `settlement_time == entry_utc`, inclusion at `settlement_time == actual_exit_utc`, delayed `2022-12-18T18:54:00Z` settlement, and long-pays-positive / short-receives-positive signs);
  - Point-in-time halt handling: block entry **only** when the reference candle `[t_entry - 1h, t_entry)` is masked or unavailable (never peeking at `[t_entry, t_entry + 1h)`), and delay exit to the first unmasked reference price when scheduled exit falls in a masked hour (explicitly testing a `1h` long entered `2022-12-18 08:00Z` exiting at `20:00Z` with `P_exit = close[19:00]` and the `18:54Z` delayed funding included);
  - `net_pf` edge cases (`zero losses` with positive wins -> `net_pf = null, infinite_profit_factor = true`; `zero wins` with losses -> `0.0`; `zero trades` or all `0.0` trades -> `null, false`), primary hourly mark-to-market `max_drawdown_bp` (marking open positions at each unmasked hourly reference price net of `7 bp` entry cost already paid and funding already settled, plus secondary `closed_trade_max_drawdown_bp`), `risk_adjusted_return = total_net_bp / max_drawdown_bp` edge cases (`max_drawdown_bp == 0` with `total_net_bp > 0` -> infinite/dominates; `total_net_bp <= 0` -> fails regardless of drawdown), `per_fold_net_pf`, `positive_fold_share`, explicit cost-assumption metadata attached to every metric block, and isolated `maker_sensitivity`;
  - Hard refusal (`ValueError`) when passed any `phase != "development"` row, any `decision_utc >= 2025-09-01T00:00:00Z`, any `holdout.parquet` path, or any price/funding lookup crossing `2025-09-01T00:00:00Z`.
- [x] Implement the deterministic development PnL engine and metric calculators in `src/okx_lab/strategy_evaluation/engine.py` and `metrics.py`.
- **Depends on** approved DM6 specs. **Files** `src/okx_lab/strategy_evaluation/__init__.py`, `engine.py`, `metrics.py`, `tests/strategy_evaluation/test_engine.py`, `test_metrics.py`. **Verify** with `& $stagePython -m pytest -q tests/strategy_evaluation/test_engine.py tests/strategy_evaluation/test_metrics.py`.

### DM6.4. Benchmarks and 15-candidate development net-PF selector

- [x] Write tests first in `tests/strategy_evaluation/test_benchmarks.py` and `test_selection.py` covering:
  - Funded long perpetual buy-and-hold over `[phase_start_utc, phase_end_utc)` with `14 bp` round-trip fills, all actual-time realized funding in `(phase_start_utc, phase_end_utc]`, halt exit blocking, hourly mark-to-market `max_drawdown_bp` and exact `risk_adjusted_return = total_net_bp / max_drawdown_bp`;
  - Deterministic 1,000-seed coin-flip distribution (`SEEDS = 202612070000..202612070999`) over the model's exact executed `(entry_utc, actual_exit_utc)` intervals and costs, verifying reproducibility across runs, per-`(seed, inst_id)` stream independence, and exact empirical exceedance percentile (`>= 951 / 1000` seeds beaten);
  - 15-candidate `(H, tau)` grid selection (`H in {1, 4, 8}` by `tau in {0.40, 0.45, 0.50, 0.55, 0.60}`, `candidate_count = 15`), `>= 200` non-overlapping trades per swap floor (`INCONCLUSIVE` if none qualifies), exact `Fraction` unweighted mean swap `net_pf` maximization, tie-break by `higher tau` then `longer H` (including infinite-PF comparison), and holdout-eligibility verdict (`ELIGIBLE` vs `DM6_ROUND_FAIL` on `net_pf > 1.2` per swap, `model.risk_adjusted_return > buy_and_hold.risk_adjusted_return` with `model.total_net_bp > 0` on each swap, and `>= 951 / 1000` coin-flip PF exceedance per swap).
- [x] Implement `benchmarks.py`, `selection.py` and the development-only CLI `evaluate-development` in `src/okx_lab/strategy_evaluation/__main__.py` (with **no** `score-holdout` command built in this round).
- **Depends on** DM6.3. **Files** `src/okx_lab/strategy_evaluation/benchmarks.py`, `selection.py`, `__main__.py`, `tests/strategy_evaluation/test_benchmarks.py`, `test_selection.py`. **Verify** with `& $stagePython -m pytest -q tests/strategy_evaluation`.

**Checkpoint after DM6.3 and DM6.4.** Review synthetic PnL engine, boundary funding, `2022-12-18 08:00Z -> 20:00Z` halt exit, hourly mark-to-market drawdown, risk-adjusted buy-and-hold edge cases, PF edge-case, coin-flip determinism, holdout-refusal and 15-candidate selection tests before running on real development predictions.

### DM6.5. Run DM6 development evaluation and stop for Round 2 review

- [x] Verify a clean working tree and all pinned SHA-256 digests for `stage-0-first` and the `1h`, `4h` and `8h` development prediction artifacts. Run `evaluate-development` across all `15` `(H, tau)` candidates (`3` horizon configurations) on `[2024-03-01T00:00:00Z, 2025-09-01T00:00:00Z)` only, writing `runs/stage-1/strategy-evaluation-dm6-development.json` and verifying byte-identical offline replay.
- [x] Confirm zero holdout files or post-`2025-09-01T00:00:00Z` prices/funding were accessed, record the Round 2 of 3 development summary and verdict (`ELIGIBLE`, `DM6_ROUND_FAIL`, or `INCONCLUSIVE`) in `task_state.md`, and **STOP** for Oguz's development review.
- **Depends on** approved DM6.2 and DM6.4 checkpoints. **Verify** with `& $stagePython -m pytest -q` and the development evaluation CLI plus replay check.

**DM6 development checkpoint (Round 2 of 3).** Review per-swap and combined PnL metrics, cost assumptions, fold stability, buy-and-hold and 1,000-seed coin-flip comparisons, selected `(H*, tau*)`, and holdout-eligibility status. Do not build or run `score-holdout` unless `eligibility_status == "ELIGIBLE"` and Oguz explicitly approves both the DM6 development review and `SPEC-strategy-evaluation.md`.

### DM6.6. One-time atomic `score-holdout` (cancelled)

- **Cancelled.** Write tests first in `tests/strategy_evaluation/test_holdout_claim.py` covering missing spec or review approvals, `DM6_ROUND_FAIL` / `DM7_ROUND_FAIL` / `INCONCLUSIVE` rejection, mismatched SHA-256 digests, exclusive atomic Stage-1-wide claim creation keyed to `stage-0-first` manifest SHA-256 (`O_CREAT | O_EXCL`), refusal on second claim across alternate `--output` or alternate horizon `H`, and retention of `failed`/`incomplete` claims after an injected interruption.
- **Cancelled.** Implement `score-holdout` and execute it once on `[2025-09-01T00:00:00Z, 2026-12-05T19:00:00Z)` at the single frozen `(H*, tau*)`, recording the final Stage 1 `PASS` or `FAIL` verdict in `task_state.md`.
- **Depends on** recorded Oguz approval of an `ELIGIBLE` development review and final approval of `SPEC-strategy-evaluation.md`.

## Stage 1 DM7 Round 3 tasks (`DM7 approved by Oguz (2026-12-07)`)

**DM7 approved by Oguz (2026-12-07).** Implement in thin verified slices (`$stagePython = '.\.venv\Scripts\python.exe'`), tests first in every slice, keeping one local commit per completed slice. Never modify `data/okx/snapshots/stage-0-first`, `runs/stage-1/signal-dataset*` (v1), `runs/stage-1/direction-model*` (v1/DM6) or `runs/stage-1/strategy-evaluation-dev*` (DM6), never inspect feature importances to alter the 23-feature allowlist, and never read or join holdout outcomes.

### DM7.1. Feature Schema Version 2 (`23`-feature) signal datasets (`1h`, `4h`, `8h`)

- [x] Write tests first in `tests/signal_dataset/test_features.py`, `test_alignment.py` and `test_dataset.py` covering:
  - Exact 23-feature ordered allowlist (`12` frozen V1 features in exact V1 order followed by `funding_rate_mean_3`, `funding_rate_mean_21`, `funding_rate_change_1`, `funding_rate_zscore_21`, `return_72h`, `return_168h`, `close_position_168h`, `realized_volatility_168h`, `volatility_ratio_24h_168h`, `other_swap_return_4h`, `return_spread_24h`);
  - Hand-computed `Decimal -> float` values and zero-denominator / insufficient-history null rules (`< 2`, `< 3` and `< 21` prior settlements, `pstdev == 0` in `funding_rate_zscore_21`, `max_high == min_low` in `close_position_168h`, `realized_volatility_168h == 0` in `volatility_ratio_24h_168h`, and masked/missing peer inputs in `other_swap_return_4h` and `return_spread_24h`);
  - Point-in-time invariance across all 23 features when perturbing any candle opening at or after `decision_utc` or any funding event with actual `settlement_time >= decision_utc` (including exact boundary exclusion at `settlement_time == decision_utc` and post-halt visibility of the delayed `2022-12-18T18:54:00Z` settlement at `decision_utc = 2022-12-18T20:00:00Z`);
  - Expected warm-up null counts at the `2022-03-01T00:00:00Z` origin (`8`, `16`, `160` rows for `2`, `3`, `21` settlements; `4`, `24`, `72`, `167`, `168` rows for `4h`, `24h`, `72h`, `close_position_168h`, `168h` return/volatility) and after the `2022-12-18` halt (`0` unmasked post-halt nulls for funding features; `4`, `24`, `72`, `167`, `168` unmasked post-halt nulls for candle features), plus preservation of `--schema-version 1` `1h` byte-for-byte output.
- [x] Implement `--schema-version {1, 2}` (default `1`) in `src/okx_lab/signal_dataset/features.py`, `dataset.py` and `__main__.py`, and run network-blocked primary and offline replay v2 builds for `1h`, `4h` and `8h` (`runs/stage-1/signal-dataset-v2-{1h,4h,8h}` and `*-replay`), verifying byte-identical Parquet and manifest SHA-256 digests and exact equality of the first 12 features and label columns with the frozen Schema Version 1 datasets.
- **Depends on** approved DM7 specs. **Files** `src/okx_lab/signal_dataset/features.py`, `dataset.py`, `__main__.py`, `tests/signal_dataset/test_features.py`, `test_alignment.py`, `test_dataset.py`. **Verify** with `& $stagePython -m pytest -q tests/signal_dataset` and the `--schema-version 2` `build` commands in [SPEC-signal-dataset.md](../SPEC-signal-dataset.md).

**Checkpoint after DM7.1 (`DM7 approved by Oguz (2026-12-07)`; approved `2026-12-08`).** Independent recomputation verified all 11 new features within `2.2e-10` relative error and confirmed exact `Decimal` zero-`pstdev` nulls and full 19-column V1 parity. Pinned Schema Version 2 dataset digests (`manifest.json` / `dataset.parquet`): `1h` `4d55edb43633ff2bdb9a60926100b85b90952541ad3d20b7f897b95f926ee5c8` / `b4fc0cfea52d34fc7c5e345061bdfcd556b3d35c28d8ef4084137cfd928e6716`; `4h` `e8d0de5796630c428478612561ca7148a9b30f4de85f71f8c251ff50c712e4bc` / `53200245c44ff9e14e0dbd8da9bb3bb9b14635f03fde20265b58455dc3edd39a`; `8h` `1158eed63d79882ace2bbe6d57188ca82ff6d0db093e6a8bb2de93bdcfe9fe4c` / `4af862520b3c0e3e924c226f677a013c9ba740f6ae52c5ca7792c9007be03505`.

### DM7.2. Schema Version 2 direction-model registry and Round 3 (`1h`, `4h`, `8h`) runs

- [x] Write tests first in `tests/direction_model/test_model_inputs.py`, `test_model.py` and `test_run.py` (committed separately at `18293b6` before implementation) covering validation of the pinned Schema Version 2 (`schema_version = 2`, 23-feature allowlist) 3-horizon dataset registry alongside the preserved Schema Version 1 registry, rejection of tampered digests or mismatched feature order, exact 23-feature CatBoost ordering, unchanged `label_end_utc < S - 24h` purge (`25`, `28`, `32` rows), unchanged CatBoost parameters/seed (`20261206`), anti-snooping suppression of `development_diagnostics.json` on v2 runs, and label-free `holdout.parquet` exports.
- [x] Update `src/okx_lab/direction_model/inputs.py`, `model.py`, `run.py` and `__main__.py` (`0613d3a`) to register the pinned Schema Version 2 datasets and approved DM7 `DM7_STRATEGY_SPEC_COMMIT` (`a7a36cf2be467ec031514c0340516ac372d56eec`). Run `preflight` and network-blocked primary + offline replay runs for `1h`, `4h` and `8h` (`runs/stage-1/direction-model-v2-{1h,4h,8h}` and `*-replay`), confirming byte-identical primary/replay digests, `68/68` fits per horizon (`3` Round 3 configurations, `204` fits total) and strict anti-snooping (zero feature-importance, classification-metric or PnL computation).
- **Depends on** approved DM7.1 checkpoint. **Files** `src/okx_lab/direction_model/inputs.py`, `run.py`, `__main__.py`, `tests/direction_model/test_model_inputs.py`, `test_run.py`. **Verify** with `& $stagePython -m pytest -q tests/direction_model` and the v2 `preflight` / `run` commands in [SPEC-direction-model.md](../SPEC-direction-model.md).

**Checkpoint after DM7.2 (`DM7 approved by Oguz (2026-12-07)`; approved `2026-12-08`).** Verified independently: `18293b6` tests before `0613d3a` implementation, byte-identical primary vs replay exports, exact 68-fold purge/row parity with v1, 10-column label-free `holdout.parquet`, and distinct v2 vs v1 development probabilities with zero metrics computed. Pinned Round 3 prediction artifact digests (`manifest.json` / `development.parquet` / `holdout.parquet`): `1h` `74280c9b8dcdcf227cfa226bc6eca78245dabe5af269134caac3eb829df94fb0` / `fc3adc047e62b4710ac500e2b9c31b288a91a44cddda464db81682922b55459c` / `27f0725f1d2174ace29846f1b0fa17ce32da4b68f4ae1406df82bf172294b543`; `4h` `dd6e5527763c882016187c953ba555c82eba6ca0a5fa7016e287867c95a0ce80` / `2b2ffc2a82bc72479dc1b6de84b62160cd98f2965aaca05b6bd546bd48497d98` / `dae60637cda125e063b32fbd554f0a68e2ce8009bc7a4077b794961e665e2966`; `8h` `8697f42567ac0890b9c5a76e87081faf776b35da13d0aad2ab58144ec4eb7935` / `3b91632053147eaf1a0dd1bc430295d0adf215e66fac67b33c3f965b6c832294` / `af23b5b2f6dfce6d62f63a039478cd360a69bde5f3791cdf2f79c3e1731ca45c`.

### DM7.3. Run DM7 Round 3 development evaluation and record terminal development verdict

- [x] Write tests first in `tests/strategy_evaluation/test_selection.py` (`0af68fd`) covering Round 3 (`development_round = 3`) evaluation on 23-feature v2 artifacts, preservation of Round 2 (`DM6_ROUND_FAIL`) behavior, and terminal verdicts for `DM7_ROUND_FAIL`, `INCONCLUSIVE` and `ELIGIBLE`. Verify that development evaluation leaves the holdout predictions and claim unopened.
- [x] Pin the three `direction-model-v2-{1h,4h,8h}` prediction digests in `src/okx_lab/strategy_evaluation/selection.py` and wire Round 3 artifact resolution in `__main__.py` (`0c6697c`). From a clean working tree, network-blocked preflight passed and one `evaluate-development` primary and one offline replay produced byte-identical `development_evaluation.json` outputs. Evaluation stayed within the development window.
- [x] Record the Round 3 of 3 result in `task_state.md`. `DM7_ROUND_FAIL` yields **`Stage 1 FAIL (development budget 3/3 exhausted)`**. Holdout remains unscored.
- **Depends on** approved DM7.2 checkpoint. **Files** `src/okx_lab/strategy_evaluation/selection.py`, `__main__.py`, `tests/strategy_evaluation/test_selection.py`, `task_state.md`. **Verify** with `& $stagePython -m pytest -q` and the Round 3 `evaluate-development` primary and replay runs.

- [x] Record independent verification on `2026-12-11` (`agent_prompt_8.md`) and publish [Stage 1 closeout](../docs/stage-1-closeout.md). Review confirmed the tests-first commit order, `159 passed, 4 skipped`, matching offline evaluation outputs and v2 prediction pins, and independent agreement across all 30 swap-cells. The reviewer confirmed `(8h, 0.55)` ranked first and buy-and-hold matched Round 2.

**Next step**

None. Project stopped by Oguz on 2026-12-11.

## Stage 1c funding carry tasks (approved)

**Stage 1c approved by Oguz (2026-12-13).** FC1 is authorized for public unsigned spot acquisition only. No carry PnL or funding statistic computation is authorized.

- [ ] **FC1 spot data:** acquire hourly BTC-USDT and ETH-USDT spot candles into `data/okx/snapshots/stage-0-spot` using existing verification, outage-mask, manifest, checksum, atomic publication, and replay rules.
- [ ] **FC2 carry engine:** tests first on synthetic fixtures, then implement long-spot/short-perpetual PnL, funding and basis attribution, 38 bp cycle cost, capital, hourly MTM, liquidation, and labeled 3x sensitivity.
- [ ] **FC3 benchmarks and gates:** tests first on synthetic fixtures, then implement R0, the three-cell R1 grid, 72h hold, selection, random timing, annualization, drawdown, hurdle, liquidation, R0 fallback, and buy-and-hold context.
- [ ] **FC4 development run and replay:** after approval and FC checkpoints, run exactly one pre-holdout evaluation and one offline replay; record the verdict and leave the holdout unopened.

All four items are **Stage 1c approved by Oguz (2026-12-13)**. Never read holdout rows for analysis.

## Stage 1b meta-labeling tasks

**Approved with amendment.** Oguz approved the [spec](../SPEC-meta-labeling.md) in chat on 2026-12-11. ML1 through ML4 used synthetic fixtures and separate test commits. ML5 ran once offline with a sequential replay. [Slice plan](plan.md#stage-1b-meta-labeling-plan)

- [x] Draft the pre-registration and plan without inspecting data or computing outcomes.
- [x] **ML1.** Test phase-scoped snapshot inputs, pinned provenance, ordered v2 features and both deterministic primary rules. Implemented and verified on synthetic fixtures (`8524347` then `cb8b98a`). Default suite: `175 passed, 4 skipped`.
- [x] **ML2.** Test then implement the shared triple-barrier resolver and labels, including actual label end, conservative touch and gap handling, deadline, mask and wall cases (`cdcd927` then `6e88339`). Default suite: `204 passed, 4 skipped`. **Checkpoint approved** in `agent_prompt_13.md`.
- [x] **ML3.** Implemented one-pass v2 features and verified oracle parity, binary walk-forward fits, fixed parameters, strict actual-end purge, class mapping, per-fit `n_tp`, `n_train` and rational `b` (`f9d4e87` then `6f6a531`). Default suite: `216 passed, 4 skipped`.
- [x] **ML4.** Implemented variable-exit accounting, independent unfiltered primary, fixed-price coin flips, exact selection and per-swap gates, and verified relative cut-off decisions and CLI refusals (`4a8c622` and `fdbe8eb` then `dbff11c`). **Checkpoint approved** in `agent_prompt_14.md`, with `226 passed, 4 skipped` independently reproduced.
- [x] **ML5.** Verified the round guard and provenance failures on synthetic inputs. Offline preflight, one primary and one sequential replay completed. The reports matched byte for byte. Round 1 returned `ROUND_FAIL`. The [closeout](../docs/stage-1b-closeout.md) records the selected cell and gates.
- **Round 2: Cancelled.** One of two possible development rounds was used.
- **ML6: Cancelled.** Round 1 failed the development gates. The holdout stays sealed and unscored.

**Next step**

Stage 1b is closed.
