# Stage 0 implementation plan

**Approved.** Deliver one named, reproducible snapshot of the longest common OKX candle and realized-funding history for BTC-USDT-SWAP and ETH-USDT-SWAP, and an offline verdict on the three-calendar-year minimum. The independent book recorder and Stage 1 model have separate module boundaries. [Approved market-data spec](../SPEC-market-data.md) · [Task checklist](todo.md)

## Implementation order

| Slice | Depends on | Deliverable and checkpoint |
|---|---|---|
| 1. Production instrument snapshot | None | Exercise the real fetch entry point against an unsigned transport fixture. Save both raw instrument responses and manifest entries. |
| 2. Historical contract terms | 1 | Resolve effective-dated values from official notices and earlier snapshots. Demonstrate a change inside a fixture window. |
| 3. Source discovery | 1 | Inventory required series back to their available boundaries. Measure funding and OI retention and discover official files. **Checkpoint:** approved 2026-12-05. |
| 6. Realized funding | 3 | Verify Sep 2021 to Feb 2022 archive contents for both swaps, reconcile REST and archive settlements (using extra REST retention as cross-check overlap only), and validate the settlement schedule including any interval change. **Checkpoint:** review funding bounds, overlap and schedule before Task 4. |
| 4. Hourly candles and overlap cross-check | 2, 3 | Use native production REST 1H bars as the primary candle source; cross-check complete archive minute-derived hours (from July 2023) over the overlap only, where missing archive minutes do not fail the gate. **Checkpoint:** replay candle validation and overlap fixtures. |
| 7. Optional OI | 3 | Measure instrument-level hourly coverage and record feature eligibility for the common window. |
| 8. Exchange outages | 3 | Apply evidenced UTC intervals at minute and hour resolution, compute duration limits and publish a consumer mask. **Checkpoint:** replay the exact limits and a one-minute overrun. |
| 9. Reproducible acquisition | 4, 6, 7, 8 | Assemble the named snapshot with frozen inputs, checksums and resumable writes. |
| 10. Offline gate | 9 | Verify the full common window, produce the JSON report on pass and failure, and reproduce a verdict from saved inputs with network access disabled. |
| 11. Stage 0 evidence | 10 | Run the real acquisition and offline verification, then record the measured interval, outcome and report path. **Checkpoint:** review evidence before Stage 1. |

After the public transport exists, contract-history research and source discovery can proceed independently. Funding, OI and outage handling can proceed alongside candle normalization once the discovery formats are known. Integrate the outputs before certifying a snapshot.

## Decisions that affect the verdict

- **Routing.** Use unsigned production data for every acquisition source. In a public route comparison on 2026-12-05, the OHLCV tuples differed on all three BTC swap bars opening at 11:00, 12:00 and 13:00 UTC on 2026-12-04. Keep the comparison opt-in. Use an offline request capture to catch a routing regression without relying on the exchange returning different prices on any particular day. [Candle comparison script](../scripts/observe_candle_routes.py)
- **Window discovery and source roles.** Freeze the as-of time and record listing times. Funding files govern the common window start because native REST 1H candles already reach December 2019, earlier than any funding archive; tick-archive candle reconstruction (former Task 5) is deferred to the backlog. Verify September 2021 to February 2022 funding files for actual BTC and ETH swap rows and schedule continuity. Treat REST funding returned beyond the documented three-calendar-month retention as cross-check overlap only, never standalone coverage. Native REST 1H bars are the primary candle source; archive minute files (from July 2023) cross-check complete overlapping hours only, and missing archive minutes there do not affect the gate. Compute the intersection from required candles and scheduled funding only, and report internal gaps over that full candidate span. [OKX historical downloads](https://www.okx.com/historical-data)
- **Historical terms.** Current instruments give an observation date. Dated notices or earlier snapshots establish which contract terms to use at a historical timestamp. Keep uncertain effective dates bounded. If an unverified contract multiplier would change required volume units, flag that validation as unresolved. [OKX instrument endpoint](https://www.okx.com/docs-v5/en/#public-data-rest-api-get-instruments)
- **Outages.** Preserve raw observations. The report distinguishes documented exchange interruptions from acquisition failures, counts shared downtime once, and exposes unavailable hourly bars for downstream features and labels. A trading interruption alone does not cancel a funding payment.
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

## Checkpoint after Task 6 (funding)

On 2026-12-05 (`as_of_utc = 2026-12-05T16:28:07.404000+00:00`), all 60 monthly funding ZIPs (5,426 archive rows per swap) and full paginated REST history (283 rows per swap, `2026-09-02T16:00:00Z` through `2026-12-05T16:00:00Z`) were verified for both `BTC-USDT-SWAP` and `ETH-USDT-SWAP`:

- **Early files (Sep 2021 to Feb 2022).** Monthly archives follow UTC+8 calendar months (`prev_month_last_day 16:00 UTC` through `month_last_day 08:00 UTC`). For both swaps, `2021-09` contains 90 exact swap rows (`2021-08-31T16:00:00Z` to `2021-09-30T08:00:00Z`), `2021-10` through `2021-12` are absent from OKX archives, `2022-01` contains 45 rows starting mid-month at `2022-01-16T16:00:00Z`, and `2022-02` contains 83 rows missing `2022-02-25T08:00:00Z`. Continuous 8-hour archive coverage begins at `2022-02-25T16:00:00Z`, and `2022-03` is the first complete archive month (93 rows).
- **REST overlap and extra retention.** Across all 267 overlapping settlements (`2026-09-02T16:00:00Z` to `2026-11-30T08:00:00Z`), 257 fall inside the documented three-calendar-month retention window (`>= 2026-09-05T16:28:07.404000Z`) and 10 fall in extra REST retention treated as cross-check overlap only (`unbacked_extra_rest_count = 0`). Both swaps achieved 267/267 exact `Decimal` rate and sign agreement (`conflict_count = 0`, `sign_mismatch_count = 0`), collapsing scientific-notation CSV strings such as `-4.970281698E-7` with fixed-point REST `realizedRate` strings.
- **Schedule, cadence and Dec 2022 outage.** Both swaps maintained an unchanged 8-hour UTC schedule (`00:00`, `08:00`, `16:00` UTC) with zero parse defects. In 2022 to January 2024 archives, OKX recorded engine execution seconds (`+1s` once on BTC; `+1s` to `+3s` on 308 ETH rows and `+61s` at `2022-12-18T08:01:01Z`); normalized records preserve actual `settlement_time_ms` alongside `scheduled_time_ms`. From `2022-02-25T16:00:00Z` (5,232 expected slots) and `2022-03-01T00:00:00Z` (5,222 expected slots) through `2026-12-05T16:00:00Z`, the sole schedule interruption on both swaps is `2022-12-18T16:00:00Z` (Alibaba Cloud HK Zone C outage), which settled late at `2022-12-18T18:54:00Z` (`BTC -0.000012515715975`, `ETH 0.0000367080042939`). From `2022-12-19T00:00:00Z` to `2026-12-05T16:00:00Z` (4,343 slots, ~3.96 years), both swaps are 100% complete even before outage masking.

Reproduce and replay offline:

```powershell
& $stagePython -m okx_lab.market_data.funding --discovery runs/stage-0/discovery-review.json --store data/okx/funding-review --report runs/stage-0/funding-review.json
& $stagePython -m okx_lab.market_data.funding --store data/okx/funding-review --offline --report runs/stage-0/funding-replay.json
```
