# Stage 0 implementation plan

**Approved.** Deliver one named, reproducible snapshot of the longest common OKX candle and realized-funding history for BTC-USDT-SWAP and ETH-USDT-SWAP, and an offline verdict on the three-calendar-year minimum. The independent book recorder and Stage 1 model have separate module boundaries. [Approved market-data spec](../SPEC-market-data.md) · [Task checklist](todo.md)

## Implementation order

| Slice | Depends on | Deliverable and checkpoint |
|---|---|---|
| 1. Production instrument snapshot | None | Exercise the real fetch entry point against an unsigned transport fixture. Save both raw instrument responses and manifest entries. |
| 2. Historical contract terms | 1 | Resolve effective-dated values from official notices and earlier snapshots. Demonstrate a change inside a fixture window. |
| 3. Source discovery | 1 | Inventory required series back to their available boundaries. Measure funding and OI retention and discover official files. **Checkpoint:** review source evidence before bulk downloads. |
| 4. Native and minute-derived candles | 2, 3 | Reconcile closed production hourly bars with complete minute-file bars. Retain missing-minute diagnostics. |
| 5. Early candle history | 4 | For uncovered early dates, validate official tick-derived candles against native hourly bars before extending the series. |
| 6. Realized funding | 3 | Reconcile REST and archive settlements, including sign, actual cadence and window edges. **Checkpoint:** replay candle and funding overlap fixtures. |
| 7. Optional OI | 3 | Measure instrument-level hourly coverage and record feature eligibility for the common window. |
| 8. Exchange outages | 3 | Apply evidenced UTC intervals at minute and hour resolution, compute duration limits and publish a consumer mask. **Checkpoint:** replay the exact limits and a one-minute overrun. |
| 9. Reproducible acquisition | 4, 5, 6, 7, 8 | Assemble the named snapshot with frozen inputs, checksums and resumable writes. |
| 10. Offline gate | 9 | Verify the full common window, produce the JSON report on pass and failure, and reproduce a verdict from saved inputs with network access disabled. |
| 11. Stage 0 evidence | 10 | Run the real acquisition and offline verification, then record the measured interval, outcome and report path. **Checkpoint:** review evidence before Stage 1. |

After the public transport exists, contract-history research and source discovery can proceed independently. Funding, OI and outage handling can proceed alongside candle normalization once the discovery formats are known. Integrate the outputs before certifying a snapshot.

## Decisions that affect the verdict

- **Routing.** Use unsigned production data for every acquisition source. In a public route comparison on 2026-12-05, the OHLCV tuples differed on all three BTC swap bars opening at 11:00, 12:00 and 13:00 UTC on 2026-12-04. Keep the comparison opt-in. Use an offline request capture to catch a routing regression without relying on the exchange returning different prices on any particular day. [Candle comparison script](../scripts/observe_candle_routes.py)
- **Window discovery.** Freeze the as-of time and record listing times. Start the archive search around March 2022. Probe both sides of the source boundaries, distinguish successful empty responses from errors, and use verified data earlier than the initial search if available. Compute the intersection from required candles and scheduled funding only. Report internal gaps over that full candidate span. [OKX historical downloads](https://www.okx.com/historical-data)
- **Historical terms.** Current instruments give an observation date. Dated notices or earlier snapshots establish which contract terms to use at a historical timestamp. Keep uncertain effective dates bounded. If an unverified contract multiplier would change required volume units, flag that validation as unresolved. [OKX instrument endpoint](https://www.okx.com/docs-v5/en/#public-data-rest-api-get-instruments)
- **Outages.** Preserve raw observations. The report distinguishes documented exchange interruptions from acquisition failures, counts shared downtime once, and exposes unavailable hourly bars for downstream features and labels. A trading interruption alone does not cancel a funding payment.
- **Publication.** Build in an incomplete snapshot location. Verify checksums and publish atomically. Offline verification names the snapshot explicitly and emits its verdict even if that snapshot fails. Keep the previous passing snapshot available.

## Verification and handoff

Run the focused tests at each checkpoint and the full offline market-data suite before the real acquisition. The final report must show where history starts and ends for each required source, how far the two instruments overlap, what the outage budget consumed, which contract terms changed and whether OI is eligible. A shorter-than-three-year result or an unresolved required gap is a useful Stage 0 finding. Record it as `FAIL` with the reason. The checklist contains the commands and per-task acceptance criteria. [Stage 0 tasks](todo.md)

## Checkpoint after Tasks 1 to 3

Public probes on 2026-12-05 found a closed 1H bar at 2022-03-01 00:00 UTC for both swaps. The earliest sampled BTC and ETH bars were 2019-12-16 06:00 and 2019-12-25 00:00 UTC respectively. Both returned the recent bar opening at 2026-12-05 13:00 UTC. These boundary samples leave intervening continuity for the candle validation task.

On both swaps, paginated funding history ended at 2026-09-02 16:00 UTC and hourly OI at 2026-10-06 15:00 UTC. The OI probe outside 60 days was empty. The funding probe one day outside three calendar months still returned six earlier settlements, illustrating why the downloader measures retention. Both families listed monthly funding files for March 2022 and candidates as early as September 2021. The funding task validates the contents and overlap. The optional OI feature remains subject to the full-window eligibility check.

Reproduce using the Task 1 manifest and the project interpreter:

```powershell
& $stagePython -m okx_lab.market_data.contract_changes --manifest data/okx/snapshots/task-1-review/manifest.json --at 2022-03-01T00:00:00Z --report runs/stage-0/terms-review.json
& $stagePython -m okx_lab.market_data.discovery --manifest data/okx/snapshots/task-1-review/manifest.json --report runs/stage-0/discovery-review.json
```

Repeat `--manifest` to compare observations. Supply `--notices FILE` for an array of instrument-specific official notices. Each record has `inst_id`, `field`, `previous`, `value`, `time` (effective or scheduled), `observed_at`, an OKX `source` URL and `kind` (`effective` or `announced`). Historical terms before the first supporting observation are unknown.
