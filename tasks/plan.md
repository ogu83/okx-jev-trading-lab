# Stage 0 implementation plan

**Approved.** Deliver one named, reproducible snapshot of the longest common OKX candle and realized-funding history for BTC-USDT-SWAP and ETH-USDT-SWAP, and an offline verdict on the three-calendar-year minimum. The independent book recorder and Stage 1 model have separate module boundaries. [Approved market-data spec](../SPEC-market-data.md) · [Task checklist](todo.md)

## Implementation order

| Slice | Depends on | Deliverable and checkpoint |
|---|---|---|
| 1. Production instrument snapshot | None | Exercise the real fetch entry point against an unsigned transport fixture. Save both raw instrument responses and manifest entries. |
| 2. Historical contract terms | 1 | Resolve effective-dated values from official notices and earlier snapshots. Demonstrate a change inside a fixture window. |
| 3. Source discovery | 1 | Inventory required series back to their available boundaries. Measure funding and OI retention and discover official files. **Checkpoint:** approved 2026-12-05. |
| 6. Realized funding | 3 | Verify Sep 2021 to Feb 2022 archive contents for both swaps, reconcile REST and archive settlements (using extra REST retention as cross-check overlap only), and validate the settlement schedule including any interval change. **Checkpoint:** approved 2026-12-05 (`2022-03-01T00:00:00Z` window start; Dec 18, 2022 `18:54Z` schedule exception documented). |
| 4. Hourly candles and overlap cross-check | 2, 3, 6 | Use native production REST 1H bars from `2022-03-01T00:00:00Z` as the primary candle source; cross-check complete archive minute-derived hours (from July 2023) over the overlap only, where missing archive minutes do not fail the gate; measure the Dec 18, 2022 trading interruption duration for Task 8. **Checkpoint:** approved 2026-12-05 (12h continuous outage cap; `<= 0.01%` archive volume warning rule). |
| 7. Optional OI | 3 | Measure instrument-level hourly coverage and record feature eligibility for the common window. |
| 8. Exchange outages | 3, 4 | Apply evidenced UTC intervals (including the Dec 18, 2022 Alibaba Cloud HK trading interruption measured at 611m merged in Task 4) at minute and hour resolution, enforce the 24h total and 12h continuous limits, and publish a consumer mask. **Checkpoint:** replay the exact limits and a one-minute overrun. |
| 9. Reproducible acquisition | 4, 6, 7, 8 | Assemble the named snapshot with frozen inputs, checksums and resumable writes. |
| 10. Offline gate | 9 | Verify the full common window, produce the JSON report on pass and failure, and reproduce a verdict from saved inputs with network access disabled. |
| 11. Stage 0 evidence | 10 | Run the real acquisition and offline verification, then record the measured interval, outcome and report path. **Checkpoint:** review evidence before Stage 1. |

After the public transport exists, contract-history research and source discovery can proceed independently. Funding, OI and outage handling can proceed alongside candle normalization once the discovery formats are known. Integrate the outputs before certifying a snapshot.

## Decisions that affect the verdict

- **Routing.** Use unsigned production data for every acquisition source. In a public route comparison on 2026-12-05, the OHLCV tuples differed on all three BTC swap bars opening at 11:00, 12:00 and 13:00 UTC on 2026-12-04. Keep the comparison opt-in. Use an offline request capture to catch a routing regression without relying on the exchange returning different prices on any particular day. [Candle comparison script](../scripts/observe_candle_routes.py)
- **Window discovery and source roles.** Freeze the as-of time and record listing times. Use `2022-03-01T00:00:00Z` as the common window start (first complete funding archive month, preserving the 2022 LUNA and FTX regimes in the training data); native REST 1H candles already reach December 2019, so tick-archive candle reconstruction (former Task 5) is deferred to the backlog. Treat REST funding returned beyond the documented three-calendar-month retention as cross-check overlap only, never standalone coverage. Record the December 18, 2022 `18:54:00Z` settlement at its actual settlement time under a documented schedule exception (official OKX Alibaba Cloud HK outage notice); it is a valid realized funding event, not a missing settlement, and does not consume the outage budget. Native REST 1H bars are the primary candle source; archive minute files (from July 2023) cross-check complete overlapping hours only, and missing archive minutes there do not affect the gate. On complete cross-check hours, any OHLC mismatch is an error, a volume difference `<= 0.01%` with exact OHLC is a logged warning, and a larger volume difference is an error. Compute the intersection from required candles and scheduled funding only, and report internal gaps over that full candidate span. [OKX historical downloads](https://www.okx.com/historical-data)
- **Historical terms.** Current instruments give an observation date. Dated notices or earlier snapshots establish which contract terms to use at a historical timestamp. Keep uncertain effective dates bounded. If an unverified contract multiplier would change required volume units, flag that validation as unresolved. [OKX instrument endpoint](https://www.okx.com/docs-v5/en/#public-data-rest-api-get-instruments)
- **Outages.** Preserve raw observations. The report distinguishes documented exchange interruptions from acquisition failures, counts shared downtime once under a **24-hour total** and **12-hour continuous** cap, and exposes unavailable hourly bars for downstream features and labels. *Dated decision note (2026-12-05):* raised the continuous outage cap from 6h to 12h after Task 4 measured the sole incident in the window (Dec 18, 2022 Alibaba Cloud HK outage, OKX-acknowledged) at 611 minutes (`10h 11m`) merged; the 6h value was an unmeasured placeholder, and the binding guards remain external evidence plus minute-measured duration per interval. Carry-forward rules for Stage 1: `signal-dataset` nulls labels and lookback features touching masked hours (including the `2022-12-18T07:00:00Z` label entering the `08:00:00Z` masked hour), and `strategy-evaluation` models the inability to exit during a trading halt. A trading interruption alone does not cancel a funding payment.
- **Publication.** Build in an incomplete snapshot location. Verify checksums and publish atomically. Offline verification names the snapshot explicitly and emits its verdict even if that snapshot fails. Keep the previous passing snapshot available.

## Verification and handoff

Run the focused tests at each checkpoint and the full offline market-data suite before the real acquisition. The final report must show where history starts and ends for each required source, how far the two instruments overlap, what the outage budget consumed, which contract terms changed and whether OI is eligible. A shorter-than-three-year result or an unresolved required gap is a useful Stage 0 finding. Record it as `FAIL` with the reason. The checklist contains the commands and per-task acceptance criteria. [Stage 0 tasks](todo.md)

## Checkpoint after Tasks 1 to 3 (approved 2026-12-05)

Public probes on 2026-12-05 found a closed 1H bar at 2022-03-01 00:00 UTC for both swaps. The earliest sampled BTC and ETH bars were 2019-12-16 06:00 and 2019-12-25 00:00 UTC respectively. Both returned the recent bar opening at 2026-12-05 13:00 UTC. These boundary samples leave intervening continuity for the candle validation task.

On both swaps, paginated funding history ended at 2026-09-02 16:00 UTC and hourly OI at 2026-10-06 15:00 UTC. The OI probe outside 60 days was empty. The funding probe one day outside three calendar months still returned six earlier settlements, illustrating why the downloader measures retention. Both families listed monthly funding files for March 2022 and candidates as early as September 2021. The funding task validates the contents and overlap. The optional OI feature remains subject to the full-window eligibility check.

Reproduce using the Task 1 manifest and the project interpreter:

```powershell
& $stagePython -m okx_lab.market_data.contract_changes --manifest data/okx/snapshots/task-1-review/manifest.json --at 2022-03-01T00:00:00Z --report runs/stage-0/terms-review.json
& $stagePython -m okx_lab.market_data.discovery --manifest data/okx/snapshots/task-1-review/manifest.json --report runs/stage-0/discovery-review.json
```

Repeat `--manifest` to compare observations. Supply `--notices FILE` for an array of instrument-specific official notices. Each record has `inst_id`, `field`, `previous`, `value`, `time` (effective or scheduled), `observed_at`, an OKX `source` URL and `kind` (`effective` or `announced`). Historical terms before the first supporting observation are unknown.

## Checkpoint after Task 6 (funding, approved 2026-12-05)

On 2026-12-05 (`as_of_utc = 2026-12-05T16:28:07.404000+00:00`), all 60 monthly funding ZIPs (5,426 archive rows per swap) and full paginated REST history (283 rows per swap, `2026-09-02T16:00:00Z` through `2026-12-05T16:00:00Z`) were verified for both `BTC-USDT-SWAP` and `ETH-USDT-SWAP`:

- **Early files (Sep 2021 to Feb 2022).** Monthly archives follow UTC+8 calendar months (`prev_month_last_day 16:00 UTC` through `month_last_day 08:00 UTC`). For both swaps, `2021-09` contains 90 exact swap rows (`2021-08-31T16:00:00Z` to `2021-09-30T08:00:00Z`), `2021-10` through `2021-12` are absent from OKX archives, `2022-01` contains 45 rows starting mid-month at `2022-01-16T16:00:00Z`, and `2022-02` contains 83 rows missing `2022-02-25T08:00:00Z`. Continuous 8-hour archive coverage begins at `2022-02-25T16:00:00Z`, and `2022-03` is the first complete archive month (93 rows).
- **REST overlap and extra retention.** Across all 267 overlapping settlements (`2026-09-02T16:00:00Z` to `2026-11-30T08:00:00Z`), 257 fall inside the documented three-calendar-month retention window (`>= 2026-09-05T16:28:07.404000Z`) and 10 fall in extra REST retention treated as cross-check overlap only (`unbacked_extra_rest_count = 0`). Both swaps achieved 267/267 exact `Decimal` rate and sign agreement (`conflict_count = 0`, `sign_mismatch_count = 0`), collapsing scientific-notation CSV strings such as `-4.970281698E-7` with fixed-point REST `realizedRate` strings.
- **Schedule, cadence and Dec 2022 outage.** Both swaps maintained an unchanged 8-hour UTC schedule (`00:00`, `08:00`, `16:00` UTC) with zero parse defects. In 2022 to January 2024 archives, OKX recorded engine execution seconds (`+1s` once on BTC; `+1s` to `+3s` on 308 ETH rows and `+61s` at `2022-12-18T08:01:01Z`); normalized records preserve actual `settlement_time_ms` alongside `scheduled_time_ms`. Under the documented schedule exception for the OKX Alibaba Cloud HK Zone C outage (`https://www.okx.com/support/hc/en-us/articles/11552626661901`), the `2022-12-18T16:00:00Z` event is recorded as a valid realized funding event at its actual `2022-12-18T18:54:00Z` settlement time (`BTC -0.000012515715975`, `ETH 0.0000367080042939`) with `outage_budget_ms = 0`, yielding 5,222/5,222 valid settlements across `[2022-03-01T00:00:00Z, 2026-12-05T16:00:00Z)` on both swaps. The approved common window start is `2022-03-01T00:00:00Z`.

Reproduce and replay offline:

```powershell
& $stagePython -m okx_lab.market_data.funding --discovery runs/stage-0/discovery-review.json --store data/okx/funding-review --report runs/stage-0/funding-review.json
& $stagePython -m okx_lab.market_data.funding --store data/okx/funding-review --offline --report runs/stage-0/funding-replay.json
```

## Checkpoint after Task 4 (candles, approved 2026-12-05)

On 2026-12-05 (`as_of_utc = 2026-12-05T17:06:31.864000+00:00`), all 140 paginated production REST 1H candle pages per swap (`[2022-03-01T00:00:00Z, 2026-12-05T17:00:00Z)`) and all 41 overlap monthly 1-minute candlestick ZIPs per swap (`2023-07` through `2026-11`, ~1.80M minute rows per swap) were verified and replayed offline with identical SHA-256 hashes:

- **Primary REST 1H coverage.** Both `BTC-USDT-SWAP` (`ctVal = 0.01`) and `ETH-USDT-SWAP` (`ctVal = 0.1`) returned **41,777 / 41,777** confirmed hourly bars (`missing_hours_utc = []`, `rest_defects = []`, all 24 bars on leap day `2024-02-29` present, and the open `2026-12-05T17:00:00Z` `confirm=0` bar skipped). Contract unit ratios (`volCcy / vol`) stayed consistent with `0.01 BTC` and `0.1 ETH` across the entire 4.76-year window.
- **Measured Dec 18, 2022 trading interruption (for Task 8).** Across all 41,777 hours on both swaps, the sole zero-volume 1H run is `[2022-12-18T09:00:00Z, 2022-12-18T18:00:00Z)` (9 full hours). Minute-level production `1m` candles measure the exact zero-volume halt as `[2022-12-18T08:40:00Z, 2022-12-18T18:50:00Z)` (610 minutes, `10h 10m`) on `BTC-USDT-SWAP` and `[2022-12-18T08:39:00Z, 2022-12-18T18:50:00Z)` (611 minutes, `10h 11m`) on `ETH-USDT-SWAP`. The merged UTC outage interval across both swaps is **`[2022-12-18T08:39:00Z, 2022-12-18T18:50:00Z)` (611 minutes = 10.1833 hours)**, affecting **11 hourly bars (`[2022-12-18T08:00:00Z, 2022-12-18T19:00:00Z)`)** per swap. Note before Task 8: `10h 11m` fits within the 24-hour total outage budget (no other outages exist in the 4.76-year span) but exceeds the spec's 6-hour continuous cap unless adjusted.
- **July 2023 to November 2026 archive minute cross-check.** After stripping binary64 float expansion artifacts in 2023 archive exports (`30066.400000000001455192` to `30066.4`) and accepting `confirm=0` on closed historical archive exports (`2023-09`, `2023-11`, `2024-05`, `2024-07`), `BTC-USDT-SWAP` matched on **29,975 / 29,976** complete hours (`99.9967%`, 0 partial hours) and `ETH-USDT-SWAP` matched on **29,929 / 29,930** complete hours (`99.9967%`, plus 46 non-blocking partial hours in `2024-04` caused by rounded auxiliary `vol_ccy` on tiny-volume minutes). Every single OHLC price matched across all ~29,976 hours on both swaps; exactly **1 hour per swap** showed a tiny archive-only volume difference while REST 1H matched REST 1m 100%:
  - `BTC-USDT-SWAP` `2026-08-01T10:00:00Z`: OHLC identical, REST 1H and REST 1m sum `92981.09` vs. `2026-08.zip` sum `92986.87` (`+5.78` contracts = `+0.0062%`, isolated to minute `10:01Z`).
  - `ETH-USDT-SWAP` `2026-07-28T07:00:00Z`: OHLC identical, REST 1H and REST 1m sum `607762.88` vs. `2026-07.zip` sum `607765.58` (`+2.70` contracts = `+0.00044%`, isolated to minute `07:42Z`).
  Under the approved cross-check rule (any OHLC mismatch = error; volume difference `<= 0.01%` with exact OHLC = logged warning; larger volume difference = error), both hours are logged warnings and primary REST 1H coverage is 41,777 / 41,777 valid on both swaps.

Reproduce and replay offline:

```powershell
& $stagePython -m okx_lab.market_data.candles --manifest data/okx/snapshots/task-1-review/manifest.json --discovery runs/stage-0/discovery-review.json --store data/okx/candles-review --report runs/stage-0/candles-review.json
& $stagePython -m okx_lab.market_data.candles --manifest data/okx/snapshots/task-1-review/manifest.json --store data/okx/candles-review --offline --report runs/stage-0/candles-replay.json
```

## Checkpoint after Tasks 7 and 8 (approved 2026-12-05)

On 2026-12-05 (`as_of_utc = 2026-12-05T17:50:25.335000+00:00`), optional OI coverage and the evidenced outage list/mask were verified across `[2022-03-01T00:00:00Z, 2026-12-05T17:00:00Z)` (41,777 hours per swap):

- **Optional OI eligibility (Task 7).** Paginated REST (`/api/v5/rubik/stat/contracts/open-interest-history?period=1H`) returned **1,439 / 41,777** hourly contract-OI observations (`3.44%`, `2026-10-06T18:00:00Z` through `2026-12-05T17:00:00Z`, zero conflicts, zero unit defects) on both `BTC-USDT-SWAP` and `ETH-USDT-SWAP`. Probing the official historical catalog confirmed no published OI archive module exists (`400 Bad Request` on module `4`; modules `1`, `2` and `3` contain trades, minute candles and funding only). Accordingly, `oi_feature_eligible = false` across Stage 1, while the full `[2022-03-01T00:00:00Z, 2026-12-05T17:00:00Z)` required candle and funding window remains intact.
- **Evidenced outages, minute-level strictness and hourly mask (Task 8).** The versioned outage list (`data/okx/outages-review/outages.json`, canonical-JSON digest `outage_list_canonical_sha256 = 430358b5ece19ceb832fe1487483f640f941b523c5a47dd3b876e0083d75d0bd` plus exact file SHA-256 `outages_file_sha256`) records the OKX-acknowledged December 18, 2022 Alibaba Cloud HK Zone C trading interruption (`https://www.okx.com/support/hc/en-us/articles/11552626661901`) at exact minute resolution: `[2022-12-18T08:40:00Z, 2022-12-18T18:50:00Z)` (610m) on `BTC-USDT-SWAP` and `[2022-12-18T08:39:00Z, 2022-12-18T18:50:00Z)` (611m) on `ETH-USDT-SWAP`.
  - **Distinct outage duration vs. affected hourly rows:** Merged simultaneous downtime counts once at **611 minutes (`10h 11m` = 10.1833 hours)**, passing both the 12-hour (`720m`) continuous limit and the 24-hour (`1,440m`) total limit, while masking **11 distinct UTC hours** (`[2022-12-18T08:00:00Z, 2022-12-18T19:00:00Z)`, i.e. 9 full zero-volume hours `09:00Z..17:00Z` plus the two partial boundary hours `08:00Z` and `18:00Z`) and **22 instrument-hour rows** across both swaps.
  - **Minute-level defect preservation and downstream consumer behavior:** Subtraction runs on the exact minute outage intervals, so an unlisted missing minute inside an already-masked hour fails validation; trading downtime does not waive funding settlements; and the consumer classifier nulls the `2022-12-18T07:00:00Z` forward label and post-halt `19:00:00Z` lookback features while keeping null labels distinct from `"no_trade"`.

Reproduce and replay offline:

```powershell
& $stagePython -m okx_lab.market_data.open_interest --manifest data/okx/snapshots/task-1-review/manifest.json --store data/okx/oi-review --report runs/stage-0/oi-review.json
& $stagePython -m okx_lab.market_data.open_interest --manifest data/okx/snapshots/task-1-review/manifest.json --store data/okx/oi-review --offline --report runs/stage-0/oi-replay.json
& $stagePython -m okx_lab.market_data.outages --store data/okx/outages-review --report runs/stage-0/outages-review.json
```

## Stage 1 signal dataset plan

**Approved.** Build the one-hour dataset defined by the [approved signal dataset spec](../SPEC-signal-dataset.md). Preserve the accepted Stage 0 evidence and use only the frozen `stage-0-first` snapshot. Record the approved cost configuration and exact feature allowlist in the dataset manifest.

| Order | Slice | Depends on | Review evidence |
|---|---|---|---|
| SD1 | Read and verify snapshot inputs | Accepted Stage 0 | Stable UTC grid, matched quote-volume rows, mask and source hashes |
| SD2 | Compute same-swap features | SD1 | Point-in-time fixtures, rolling ratios, strict funding join and post-halt recovery |
| SD3 | Join peer features and UTC calendar | SD2 | Exact alignment, independent peer nulls and decision-time calendar values |
| SD4 | Classify forward labels | SD1 | Inclusive 14 bp boundaries, one- and four-hour alignment, and the December 18 regression |
| SD5 | Publish and replay the dataset | SD3, SD4 | Two matching offline one-hour builds with versioned Parquet and manifests |

SD4 can proceed once SD1 establishes the row and mask contract. Review input provenance, feature windows, peer nulls, funding cutoff and the ±14 bp boundaries together after SD4. SD5 follows checkpoint approval. Record label diagnostics only with the approved frozen configuration. The checklist specifies the acceptance cases and commands. [Stage 1 checklist](todo.md#stage-1-signal-dataset-tasks)

## Stage 1 direction-model plan

**Approved.** Implement repeatable walk-forward prediction runs and development diagnostics under the [approved direction-model spec](../SPEC-direction-model.md). Holdout predictions are exported and hashed in the model run. The separate one-time scoring command belongs to the strategy-evaluation work and depends on its approved spec.

| Order | Slice | Depends on | Review evidence |
|---|---|---|---|
| DM1 | Verify dataset and define folds | Approved signal dataset | Pinned hashes, exact feature order, both split boundaries and strict 24-hour purge |
| DM2 | Fit and predict with frozen parameters | DM1 | Deterministic CPU fixture, class mapping and per-fold fit audit |
| DM3 | Apply provisional decisions and score development | DM2 | Threshold and abstention fixtures, known diagnostic values, no holdout scoring |
| DM4 | Publish and replay a prediction run | DM3 | Retry behavior, complete prediction exports, stable hashes and separated development diagnostics |
| DM5 | Run on the approved dataset and review development | DM4 and predeclared strategy-evaluation threshold rule | Versioned outputs and development-only results |

DM1 through DM4 use synthetic data for testing. Before producing any real development result, record the strategy-evaluation threshold selection rule and grid, the trade counting convention, the 200-trades-per-swap minimum, and the tie-break policy. Keep the final selection and scoring code in the strategy-evaluation plan. If no candidate qualifies, record INCONCLUSIVE and leave scoring pending.

After development review and approval of the strategy-evaluation spec, the scorer will verify the approved selection and the published prediction hash. It will claim scoring once per approved dataset hash, then score the saved holdout predictions at the final threshold. The scorer's tests will exercise missing approval, mismatched digests, concurrent invocations and interrupted claims with fixtures. [Direction-model checklist](todo.md#stage-1-direction-model-tasks)

**DM5 verdict (2026-12-07, tagged `dm5-v1`, round 1 of 3).** Procedure PASS, economics FAIL ([DM5 review](dm5-review.md)). `tau = 0.50` is not frozen for holdout, and the holdout remains unscored. Path A adds multi-horizon evaluation and net-profit-factor selection on development data in DM6.

## Stage 1 DM6 multi-horizon and strategy-evaluation plan (`DM6 approved by Oguz (2026-12-07)`)

**DM6 approved by Oguz (2026-12-07).** Implement in thin verified slices under the approved DM6 amendments in [SPEC.md](../SPEC.md), [SPEC-signal-dataset.md](../SPEC-signal-dataset.md), [SPEC-direction-model.md](../SPEC-direction-model.md) and [SPEC-strategy-evaluation.md](../SPEC-strategy-evaluation.md). Keep `runs/stage-1/signal-dataset/`, `runs/stage-1/direction-model/` (`dm5-v1`) and all holdout rows untouched throughout development round 2 of 3.

| Order | Slice | Depends on | Review evidence and checkpoint |
|---|---|---|---|
| DM6.1 | Multi-horizon signal datasets (`1h`, `4h`, `8h`) and `1h` byte-for-byte proof | Approved DM6 specs | Tests for `4h`/`8h` offsets, generalized mask propagation across all `H` forward hours, and `window_end` counts; network-blocked `1h` build matching frozen `42593c94...` byte-for-byte; reproducible network-blocked `4h` and `8h` Parquet builds. **Checkpoint:** pin `4h` and `8h` dataset/manifest SHA-256 hashes before model fitting. |
| DM6.2 | Multi-horizon direction-model registry, `H <= 8h` purge tests and `4h`/`8h` runs | Approved DM6.1 checkpoint | Pinned 3-horizon hash registry, fixture tests proving `label_end_utc < S - 24h` purges `25`/`28`/`32` rows and preserves the 24h feature embargo, and `4h`/`8h` prediction runs (`3` horizon configurations across `{1h, 4h, 8h}`, `68` fits each, label-free holdout exports, pinned DM6 spec commit). **Checkpoint:** verify manifests, `68/68` fits per horizon and label-free holdout schemas. |
| DM6.3 | Development PnL engine: non-overlap, funding boundaries, halts, hourly MTM drawdown, PF edge cases, holdout refusal | Approved DM6 specs | Synthetic tests for non-overlapping `H`-hour holds, phase-end horizon guard (`< 2025-09-01T00:00:00Z`), `14 bp` taker+slippage costs, actual-time funding in `(entry, exit]` (boundary exclusion/inclusion and delayed `18:54Z` settlement), point-in-time halt entry check (`[t_entry - 1h, t_entry)` only) and `2022-12-18 08:00Z -> 20:00Z` halt-extended exit, `net_pf` zero-loss/zero-trade edge cases, primary hourly mark-to-market `max_drawdown_bp` (plus secondary closed-trade drawdown) and `risk_adjusted_return` edge cases, isolated maker sensitivity, and hard holdout refusal. |
| DM6.4 | Funded buy-and-hold, 1,000-seed coin flip and 15-candidate net-PF selector | DM6.3 | Synthetic tests for funded long buy-and-hold (hourly mark-to-market drawdown and `risk_adjusted_return`), deterministic 1,000-seed coin flip (`202612070000..202612070999`, `>= 951/1000` strict exceedance), exact `Fraction` mean swap `net_pf` selection over `15` `(H, tau)` candidates, `>= 200` trades/swap floor, `higher tau` then `longer H` tie-break, and `ELIGIBLE` vs `DM6_ROUND_FAIL` vs `INCONCLUSIVE`. **Checkpoint:** synthetic engine + selector suite review before running on real development data. |
| DM6.5 | Real DM6 development evaluation and Round 2 review | Approved DM6.2 and DM6.4 checkpoints | Versioned development report (`15` candidates, `3` horizon configurations, cost metadata next to every metric, benchmarks, eligibility verdict, round `2 of 3`). **STOP for DM6 development review.** |
| DM6.6 | One-time atomic `score-holdout` (deferred; build only after `ELIGIBLE` review + spec approval) | Approved DM6.5 `ELIGIBLE` review and approved `SPEC-strategy-evaluation.md` | Fixture tests for missing approvals, `DM6_ROUND_FAIL`/`INCONCLUSIVE` rejection, digest mismatches, Stage-1-wide atomic claim keyed to `stage-0-first` (`O_CREAT | O_EXCL`), concurrent claims and incomplete claims; single holdout evaluation at frozen `(H*, tau*)`. |

DM6.3 and DM6.4 use synthetic fixtures only and can be developed alongside DM6.1/DM6.2 once the DM6 specs are approved, but DM6.5 runs only after both the 3-horizon prediction checkpoint (DM6.2) and the synthetic PnL engine/selector checkpoint (DM6.4) are approved. Under the 3-round development budget (`dm5-v1` = round 1, DM6 = round 2), holdout remains unscored if DM6 finishes as `DM6_ROUND_FAIL` or `INCONCLUSIVE`, and Stage 1 records `Stage 1 FAIL (development budget 3/3 exhausted)` without scoring holdout if round 3 also finishes as `ROUND_FAIL` or `INCONCLUSIVE`. [DM6 task checklist](todo.md#stage-1-dm6-tasks-dm6-approved-by-oguz-2026-12-07)

**DM6.5 verdict (2026-12-07, round 2 of 3).** `DM6_ROUND_FAIL` (`runs/stage-1/strategy-evaluation-dev/development_evaluation.json`, SHA-256 `bdadf674d322baeb5fce599a92a2ad1c413b0e183b62a0b37678accc2043d449`, verified by independent float recomputation). Selected `(H*, tau*) = (8h, 0.55)` (`unweighted_mean_swap_net_pf = 0.951258`) missed all three per-swap holdout-eligibility gates; `(8h, 0.55)` is not frozen and the holdout remains unscored. Oguz approved spending final development round 3 of 3 on new point-in-time feature families (`<= 168h` lookback) from `stage-0-first` only, keeping everything else fixed.

## Stage 1 DM7 Round 3 feature-amendment plan (`DM7 approved by Oguz (2026-12-07)`)

**DM7 approved by Oguz (2026-12-07).** Implement final development round 3 of 3 in thin verified slices only after Oguz approves the DM7 spec amendments in [SPEC.md](../SPEC.md), [SPEC-signal-dataset.md](../SPEC-signal-dataset.md), [SPEC-direction-model.md](../SPEC-direction-model.md) and [SPEC-strategy-evaluation.md](../SPEC-strategy-evaluation.md). Keep all V1 (`dm5-v1`) and DM6 datasets, model artifacts, evaluation outputs and holdout rows untouched. Under the predeclared anti-snooping rule, the 23-feature Schema Version 2 allowlist is fixed before any v2 build, and no feature importance review, selection or ablation may modify it after outputs are seen.

| Order | Slice | Depends on | Review evidence and checkpoint |
|---|---|---|---|
| DM7.1 | Feature Schema Version 2 (`23`-feature) signal datasets for `1h`, `4h` and `8h` | Approved DM7 specs | Synthetic tests first for all `11` new features (funding dynamics `mean_3`, `mean_21`, `change_1`, `zscore_21` with strict `settlement_time < decision_utc` boundary and zero variance; `return_72h`, `return_168h`, `close_position_168h` including flat-range zero denominator; `realized_volatility_168h` and `volatility_ratio_24h_168h`; `other_swap_return_4h` and `return_spread_24h`), future-perturbation invariance across all `23` features, warm-up and post-halt null counts, and `--schema-version 1` `1h` byte-for-byte preservation; network-blocked `--schema-version 2` builds and offline replays for `1h`, `4h` and `8h` (`runs/stage-1/signal-dataset-v2-{1h,4h,8h}{,-replay}`). **Checkpoint:** verify byte-identical primary/replay digests, development feature non-null counts, and pin the three v2 dataset/manifest SHA-256 hashes before DM7.2. |
| DM7.2 | Schema Version 2 direction-model registry and `1h`, `4h` and `8h` Round 3 runs | Approved DM7.1 checkpoint | Tests first for the pinned Schema Version 2 (`schema_version = 2`, 23-feature order) 3-horizon registry while preserving the Schema Version 1 registry; `preflight` plus network-blocked `run` and offline replay for `1h`, `4h` and `8h` into `runs/stage-1/direction-model-v2-{1h,4h,8h}{,-replay}` (`3` Round 3 configurations, `68` fits each, `204` fits total, pinned approved DM7 spec commit, label-free `holdout.parquet`). **Checkpoint:** verify manifests, `68/68` fits per horizon, Parquet SHA-256 digests and label-free holdout schemas before DM7.3. |
| DM7.3 | Round 3 development strategy evaluation and terminal development verdict | Approved DM7.2 checkpoint | Tests first for Round 3 pinned v2 artifact registry, `development_round = 3`, `DM7_ROUND_FAIL` status and `stage1_terminal_verdict = "Stage 1 FAIL (development budget 3/3 exhausted)"` on non-eligible Round 3 outcomes while preserving DM6 Round 2 tests; network-blocked `evaluate-development` primary and offline replay to `runs/stage-1/strategy-evaluation-dm7-dev{,-replay}`. **STOP:** if `ELIGIBLE`, await Oguz's decision on one-time holdout scoring; if `DM7_ROUND_FAIL` or `INCONCLUSIVE`, record `Stage 1 FAIL (development budget 3/3 exhausted)` with holdout never scored. |

## Stage 1c funding carry plan

**Stage 1c draft, pending approval (2026-12-13).** Implement only after approval of [SPEC-funding-carry.md](../SPEC-funding-carry.md).

| Order | Slice | Depends on | Review evidence |
|---|---|---|---|
| FC1 | Spot data | Approved spec | Spot snapshot manifest, verification, outage mask, checksums, and offline replay |
| FC2 | Carry engine | FC1 contract | Synthetic four-fill costs, funding interval, basis PnL, capital, MTM, liquidation, and 1x/3x tests |
| FC3 | Benchmarks and gates | FC2 | Synthetic R0/R1 grid, 72h hold, selection, random timing, hurdle, drawdown, liquidation, and fallback tests |
| FC4 | Development run and replay | FC1, FC2, FC3, Oguz approval | One pre-holdout run plus replay, immutable report, and unopened holdout |

Every slice is **Stage 1c draft, pending approval (2026-12-13)**. No slice authorizes network access or real-data computation.

## Stage 1b meta-labeling plan

**Stage 1b closed FAIL on 2026-12-11.** Oguz approved the [meta-labeling spec](../SPEC-meta-labeling.md) with the relative cut-off amendment and initially authorized ML1 and ML2. The plan called for tests in separate commits before implementation, offline development and separate authorization for ML6. The holdout remains sealed and unscored.

| Order | Slice | Depends on | Review evidence and checkpoint |
| --- | --- | --- | --- |
| ML1 | Phase-scoped snapshot inputs and deterministic primary rules | Approved Stage 1b spec | Synthetic tests for provenance, exact 23-feature order, phase wall, and positive, negative, zero and null rule returns. Verify future-bar perturbations preserve inputs and side. |
| ML2 | Shared triple-barrier resolver and binary labels | ML1 | Synthetic tests for long and short touches, ties, adverse gaps, deadline priority, masked deadlines, halt extension and phase-wall refusal. Verify actual label end and label/exit agreement. **Checkpoint:** review only synthetic outputs before wiring folds. |
| ML3 | Binary monthly walk-forward model and prediction boundary | Approved ML2 checkpoint | Synthetic tests for fixed parameters, ordered inputs, binary class mapping, strict actual-label-end purge, missing-class failure and exact post-purge base-rate computation. Verify development-only outputs and per-fit `n_tp`, `n_train` and `b` in the manifest. |
| ML4 | Execution, matched primary baseline and selector | ML2 and ML3 | Synthetic tests for non-overlap, boundary funding, MTM, fixed-interval coin flips, independent primary book and all four gates, exact `Fraction` cut-off comparison, `p*_fold > 1` abstention and higher-`delta` tie-break. Verify phase-scoped CLI and stable reports. **Checkpoint:** approve the synthetic suite and immutable round protocol before real-data preflight. |
| ML5 (Done, `ROUND_FAIL`) | Round 1 development preflight and one-shot grid | Approved ML3 and ML4 checkpoints | Test manifest tamper rejection and the round guard first. Record the spec and code pins, review preflight, then run the approved 12-cell development grid and one byte-identical offline replay. Publish a single performance readout. **STOP for review.** An optional Round 2 needs a written diagnosis, reviewed amendment and separate authorization. |
| ML6 (Cancelled) | One-time holdout claim and frozen-cell scoring | Reviewed `ELIGIBLE` development verdict and Oguz's separate authorization | Test missing approvals, changed pins, concurrent claims, persistent interrupted claims and phase isolation using fixtures before real access. Create the exclusive shared claim and score the single frozen cell once. |

**Round 2: Cancelled.** Oguz closed Stage 1b after Round 1. The [closeout](../docs/stage-1b-closeout.md) records the outcome.

Use `.\.venv\Scripts\python.exe -m pytest -q tests/meta_labeling` after each implementation slice. Keep Stage 1 artifacts frozen and Stage 1b outputs separate. The [checklist](todo.md#stage-1b-meta-labeling-tasks) records each review gate.
