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

**Checkpoint after 1 to 3 reached.** Replayed the fixture suite and inspected both instruments at March 2022 and December 2026. The measured source bounds and reproduction commands are in [the plan](plan.md#checkpoint-after-tasks-1-to-3).

### 4. Reconcile hourly candles and archived minutes

- [ ] Normalize confirmed production bars and derive hourly OHLCV from 60 unique closed archive minutes in matching contract units. Retain source keys, partial hours and individual missing-minute intervals. Collapse equal overlaps and surface disagreements for validation.
- **Depends on** 2, 3. **Files** `candles.py`, `test_candles.py`, candle REST and minute-file fixtures.
- **Verify** with `& $stagePython -m pytest -q tests/market_data/test_candles.py`. Include incomplete bars, leap day, conflicting sources and minute-level coverage across an hour boundary.

### 5. Extend early candle coverage where supported

- [ ] For early dates beyond verified hourly REST and minute files, query official per-instrument trade archives. Reconstruct in trade order with historical volume units and compare OHLCV in a native overlap. Publish an earlier bound only with documented file completeness and agreement. Preserve unexplained empty hours.
- **Depends on** 4. **Files** `candles.py`, `trade_archive.py`, `test_trade_archive.py`, trade archive fixture.
- **Verify** with `& $stagePython -m pytest -q tests/market_data/test_trade_archive.py`. Reproduce a native bar and report an incomplete partition or unreconcilable overlap.

### 6. Reconcile realized funding and its schedule

- [ ] Join paginated REST and official funding files on instrument and settlement time. Validate the signed realized rate, historical schedule and expected events at both boundaries. Surface missing settlements or conflicting rates with source evidence.
- **Depends on** 3. **Files** `funding.py`, `test_funding.py`, funding REST and archive fixtures.
- **Verify** with `& $stagePython -m pytest -q tests/market_data/test_funding.py`. Cover negative, zero, forecast-only and missing rates, an interval change, and identical and conflicting overlaps.

**Checkpoint after 4 to 6.** Run the candle and funding tests together. Confirm a source overlap yields one normalized record and an unresolved defect retains its instrument, timestamp and provenance.

### 7. Determine optional OI eligibility

- [ ] Normalize contract-level hourly OI from REST, check official archive availability and calculate coverage for each instrument. Expose an eligibility decision for any supplied common window. Short or unavailable OI disables the feature across both instruments.
- **Depends on** 3. **Files** `open_interest.py`, `test_open_interest.py`, OI fixture.
- **Verify** with `& $stagePython -m pytest -q tests/market_data/test_open_interest.py`. Confirm a short history on either swap drops OI while retaining the required-series interval.

### 8. Publish evidenced outage intervals and the hourly mask

- [ ] Define the versioned outage list with UTC dates, instruments, affected activity and evidence references. Validate scope and merge intervals for the 24-hour total and six-hour continuous limits. Preserve minute-level defects and publish per-instrument hourly availability for downstream null features and labels.
- **Depends on** 3. **Files** `outages.py`, `test_outages.py`, outage list and minute-gap fixture.
- **Verify** with `& $stagePython -m pytest -q tests/market_data/test_outages.py`. Test exact limits, a one-minute overrun for each limit, shared outages, an outage on only one swap, an uncovered minute in an already masked hour, and trading downtime during a funding settlement. A consumer fixture must distinguish a null label from a no-trade label.

**Checkpoint after 7 and 8.** Confirm OI cannot shorten the window and the hourly mask cannot excuse unlisted minutes. Compare the distinct outage duration with the count of affected hourly rows.

### 9. Assemble a reproducible snapshot

- [ ] Complete `fetch --window longest-common`. Freeze the as-of time and acquisition inputs, assemble all series and evidence, verify checksums and publish the snapshot atomically. Interrupt and resume an acquisition, preserving its identity and any previously validated snapshot.
- **Depends on** 4, 5, 6, 7, 8. **Files** `__main__.py`, `snapshot.py`, `test_snapshot.py`, acquisition fixture.
- **Verify** with `& $stagePython -m pytest -q tests/market_data/test_snapshot.py`. Repeated inputs must produce the same normalized rows, provenance and window. A failed replacement must leave prior evidence readable.

### 10. Produce the offline Stage 0 verdict

- [ ] From the named snapshot, determine the longest common required-series interval and write the coverage JSON. Account separately for observed rows, known outages, unexplained gaps, conflicts, source limits, historical terms and optional OI. Return zero only for a passing gate.
- **Depends on** 9. **Files** `__main__.py`, `coverage.py`, `test_coverage.py`, multi-year boundary fixtures.
- **Verify** with `& $stagePython -m pytest -q tests/market_data/test_coverage.py`. Test a span longer than three years, an exact three-calendar-year span crossing leap day, one hour short, different instrument starts, and a long history with an internal defect. Offline reruns of the same snapshot must agree.

### 11. Measure the actual Stage 0 outcome

- [ ] Run the offline suite, acquire the longest available history and verify the named snapshot offline. Record the interval, evidence paths, OI eligibility, outage totals, contract changes and pass/fail in `task_state.md`. A failure includes its affected instrument, series, dates and reason.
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

- [ ] Derive the project-wide requirements document from approved module specs.
- [ ] Plan Stage 1 after the Stage 0 gate and the relevant module spec approvals.
- [ ] Implement subsequent stages in verified slices under their respective gates.
