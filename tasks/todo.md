# Stage 0 tasks

The following tasks implement the approved `market-data` module. Run commands in PowerShell from the repository root. After creating the Python 3.11 venv, set `$stagePython = '.\.venv\Scripts\python.exe'`. Proposed source paths below are relative to `src/okx_lab/market_data/`, and test filenames to `tests/market_data/`. [Stage 0 plan](plan.md) · [Acceptance contract](../SPEC-market-data.md)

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

- [ ] Reconstruct early candles from official tick-trade archives if a future stage needs pre-December-2019 swap bars (dropped from Stage 0 Task 5; native REST 1H candles reach December 2019, earlier than any funding coverage).
- [ ] Derive the project-wide requirements document from approved module specs.
- [ ] Plan Stage 1 after the Stage 0 gate and the relevant module spec approvals.
- [ ] Implement subsequent stages in verified slices under their respective gates.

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

- [x] Freeze 5 bp taker fee and 2 bp adverse slippage per fill in versioned configuration. Test exact ±0.0014 returns as `no_trade` and nearest fixture returns just inside and outside both boundaries. Funding cash flows belong to strategy evaluation.
- [x] Validate one- and four-hour horizons, decision and label-end times, both swaps' 07:00 UTC outage labels, masked intermediate hours, missing inputs and terminal nulls. Test that a future price change can alter the label without altering features.
- **Depends on** SD1. **Files** `labels.py`, `test_labels.py`. **Verify** with `& $stagePython -m pytest -q tests/signal_dataset/test_labels.py`.

**Combined checkpoint after SD1–SD4.** Review input provenance, feature windows, peer nulls, the strict funding cutoff and the exact ±14 bp boundaries. Approved.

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

- [ ] Verify the committed strategy-evaluation protocol fixes the tau grid, selection criterion, trade counting convention, tie-break rule, 200-per-swap minimum and INCONCLUSIVE outcome. Record its commit hash in the run manifest before training. Run preflight and the approved model configuration. Confirm the prediction artifact covers both periods, is hashed, and reports development diagnostics only.
- **Depends on** DM4 and the predeclared selection protocol. **Verify** with the commands below.

```powershell
& $stagePython -m pytest -q
& $stagePython -m okx_lab.direction_model preflight --dataset runs/stage-1/signal-dataset
& $stagePython -m okx_lab.direction_model run --dataset runs/stage-1/signal-dataset --output runs/stage-1/direction-model
```

**Development checkpoint.** Review development results and freeze a qualifying threshold under the approved selection rule. The strategy-evaluation plan will cover the separate `score-holdout` command and its atomic one-time claim. Holdout scoring requires both development review approval and strategy-evaluation spec approval.
