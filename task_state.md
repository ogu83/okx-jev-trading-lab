# Task State

<!-- Claude maintains this file during the session.
     Update it after every significant step so the state survives compaction.
     The compaction_save.ps1 hook timestamps each compaction automatically. -->

## Current task (2026-12-05)
Simplified Task 4 (primary REST 1H candles from `2022-03-01T00:00:00Z`, July 2023+ archive minute overlap cross-check, and measured Dec 18, 2022 trading interruption duration) is complete. The Task 4 checkpoint is ready for review in [tasks/plan.md](tasks/plan.md#checkpoint-after-task-4-candles) and local `runs/stage-0/candles-review.json`. Tasks 7 to 11 remain pending. [Task checklist](tasks/todo.md)

## Done
- [x] 2026-12-05: idea refined (vault `docs/ideas/okx-jev-futures-trading-lab.md`, copied here as IDEA.md); direction A chosen: CatBoost direction + Jev regime/news gate, NautilusTrader, $500-2K at <=3x only after demo passes
- [x] 2026-12-05: kickoff files: CLAUDE.md, IDEA.md, SPEC.md (stub), requirements.md (stub), tasks/plan.md (stub), tasks/todo.md, task_state.md, .hooks/, .claude/settings.json, .gitignore, git init on main
- [x] Split `book-recorder` from the historical data gate, recorded the Stage 1 requirements by module, and checked the published OKX source limits for the Stage 0 draft.
- [x] Incorporated documented outage limits, unsigned production acquisition, longest-common-window discovery and effective-dated instrument metadata. Updated the repository's credentialed-client rule.
- [x] On 2026-12-05 the public candle observation ran on Python 3.11. All three BTC-USDT-SWAP bars opening on 2026-12-04 at 11:00, 12:00 and 13:00 UTC returned different OHLCV tuples on flags 0 and 1.
- [x] Drafted the Stage 0 dependency order, acceptance checks and offline replay procedure.
- [x] Captured unsigned production instrument metadata for both swaps. Verified all six contract fields and both SHA-256 hashes in the local `data/okx/snapshots/task-1-review/manifest.json`. Six offline instrument tests passed on Python 3.11.
- [x] 2026-12-05: Checkpoint 1 to 3 approved; updated `tasks/plan.md` and `tasks/todo.md` (dropped Task 5 to backlog, moved Task 6 ahead of simplified Task 4, scoped extra REST funding retention and July 2023+ archive minutes to overlap cross-checks).
- [x] 2026-12-05: Completed Task 6 (`funding.py`, `test_funding.py`, 28 market-data tests passing). Audited all 60 monthly funding ZIPs (5,426 rows/swap) and 283 paginated REST rows/swap (`data/okx/funding-review`, `runs/stage-0/funding-review.json`, offline replay `runs/stage-0/funding-replay.json`): `2021-09` has 90 rows, `2021-10..2021-12` are absent, `2022-01` starts `2022-01-16T16:00:00Z` (45 rows), `2022-02` misses `2022-02-25T08:00:00Z` (83 rows), 267/267 REST-vs-archive overlap settlements match in sign and `Decimal` rate (257 within 3m retention, 10 extra cross-check), and the 8h schedule from `2022-02-25T16:00:00Z` has a single delayed outage settlement (`2022-12-18T16:00:00Z` settled at `2022-12-18T18:54:00Z`) and 4,343/4,343 uninterrupted slots from `2022-12-19T00:00:00Z` onward.

- [x] 2026-12-05: Funding checkpoint approved; added `ScheduleException` for `2022-12-18T16:00:00Z -> 18:54:00Z` (`5,222/5,222` valid realized settlements from `2022-03-01T00:00:00Z`) and set `2022-03-01T00:00:00Z` as the approved window start.
- [x] 2026-12-05: Completed simplified Task 4 (`candles.py`, `test_candles.py`, 36 market-data tests passing). Verified 41,777/41,777 primary REST 1H bars per swap (`2022-03-01T00:00:00Z` to `2026-12-05T17:00:00Z`, zero missing REST hours, zero REST defects), measured the Dec 18, 2022 Alibaba Cloud HK trading halt (`[2022-12-18T08:39:00Z, 2022-12-18T18:50:00Z)` = 611 minutes / 10h 11m merged, 11 affected hourly bars `[08:00Z, 19:00Z)`), and cross-checked 41 monthly archive minute files (`29,975/29,976` BTC and `29,929/29,930` ETH exact OHLCV matches, surfacing 1 single-minute archive volume discrepancy per swap: BTC `2026-08-01T10:00:00Z` `+0.0062%`, ETH `2026-07-28T07:00:00Z` `+0.00044%`).

## Next step
Await Task 4 checkpoint review before Tasks 7 and 8 (specifically: (a) how to treat the two minor archive-vs-REST volume discrepancies where REST 1H equals REST 1m 100%, and (b) the 10h 11m Dec 18, 2022 continuous halt vs. `SPEC-market-data.md`'s 6-hour continuous outage cap). Evidence is in `tasks/plan.md` and local `runs/stage-0/candles-review.json`.

## Blockers / open decisions
- OKX account region (EEA vs global) affects available perps and demo features
- News source for Stage 3 (CryptoPanic / RSS / X)
- 24/7 host for Stage 3+ (Mac Mini M4 vs VPS)

## Notes
- Gate before any Jev spend: Stage 1 must show profit factor > 1.2 out of sample over >= 12 months net of fees, funding and slippage.
