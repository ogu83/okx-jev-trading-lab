# Task State

<!-- Claude maintains this file during the session.
     Update it after every significant step so the state survives compaction.
     The compaction_save.ps1 hook timestamps each compaction automatically. -->

## Current task (2026-12-11)
**Stage 1b closed FAIL (Round 1 `ROUND_FAIL`, Round 2 closed by Oguz on 2026-12-11).** Holdout sealed. See the [Stage 1b closeout](docs/stage-1b-closeout.md) and [Stage 1 closeout](docs/stage-1-closeout.md).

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

- [x] 2026-12-05: Task 4 checkpoint approved; raised continuous outage cap from 6h to 12h (keeping 24h total) with dated decision note in `SPEC-market-data.md`, `tasks/plan.md` and `tasks/todo.md`; updated archive candle cross-check rule (`<= 0.01%` vol diff with exact OHLC = logged warning; refreshed `runs/stage-0/candles-review.json` to `valid = true` on both swaps); carried forward `2022-12-18T07:00:00Z` label/lookback nulling and halt exit blocking to `SPEC.md` and `SPEC-market-data.md`.
- [x] 2026-12-05: Completed Tasks 7 and 8 (`open_interest.py`, `test_open_interest.py`, `outages.py`, `test_outages.py`; 47 market-data tests passing). Verified `oi_feature_eligible = false` (`1,439/41,777` hours per swap, `2026-10-06T18:00:00Z` to `2026-12-05T17:00:00Z`, no catalog backfill) while preserving the full `[2022-03-01T00:00:00Z, 2026-12-05T17:00:00Z)` window; published the versioned outage list and hourly mask (`611m` / `10h 11m` merged distinct outage duration vs. `11` distinct masked UTC hours / `22` instrument-hour rows).

## Stage 0 measurement (2026-12-05)

- The acquisition froze at **2026-12-05 19:52:23.010 UTC**. The approved common interval is **[2022-03-01 00:00, 2026-12-05 19:00) UTC**. The evidence index is `data/okx/snapshots/stage-0-first/manifest.json`.
- Each swap has 41,779/41,779 native hourly candles and 5,223/5,223 scheduled realized funding settlements. Both exhibit one accepted archive-only volume warning and zero unresolved required-series gaps. The December 2022 delayed funding settlement is retained at its actual time.
- The documented outage consumed 611 minutes, within the 12-hour continuous and 24-hour aggregate limits. It masks 11 distinct hours and 22 instrument-hour rows. Open interest covers 1,439 hours per swap and is ineligible for Stage 1.
- The snapshot contains current contract terms for each instrument and no confirmed historical change notices. Historical terms at the window start remain unknown. Candle volumes are sourced directly in contracts.
- Both network-blocked verifications returned exit 0 and PASS. `runs/stage-0/coverage.json` and `runs/stage-0/replay.json` match byte-for-byte, SHA-256 `22c1643df6206aaeedeb425c994c98bdbbf0c47e7ee9255aea6b36ecaaf6c3f7`. The outage report, hourly mask and manifest agree on the canonical list digest and the separate file digest. All 56 tests passed.

## Signal dataset checkpoint (2026-12-06)

SD1-SD4 were approved and SD5 is complete. Two network-blocked one-hour builds read only `stage-0-first`. All 83,558 rows matched, and the Parquet and manifests also matched byte-for-byte. Parquet SHA-256 is `42593c9460587f3d8e5e4ed4abd12e5316589d796d0b6f6ebf63c99458bfeb69`. Build artifacts are in `runs/stage-1/signal-dataset/` and `runs/stage-1/signal-dataset-replay/`.

All 83,558 feature-to-label joins matched. On both swaps, the December 18, 2022 07:00 UTC bar maps to an 08:00 decision and a 09:00 label end. Its forward bar is masked. The ordinary BTC bar at December 17, 2022 07:00 UTC maps to the same hour offsets. Its entry and exit references of 16,743.30 and 16,718.60 USDT give -14.7522 bp and class `short`.

Seed `20261206` selected 200 decision times. Five additional cutoffs on December 18 at 08:00 and 18:00 to 21:00 UTC covered the trading halt, the delayed 18:54 settlement and the first unmasked decision. Recomputing at each cutoff from its truncated inputs produced 410 exact feature-row matches. The full suite ran with `OKX_DATASET_CHECKPOINT=1` and all 83 tests passed.

| Swap | Long | Short | No trade | Valid | Masked | Missing input | Window end |
|---|---:|---:|---:|---:|---:|---:|---:|
| BTC-USDT-SWAP | 13,318 | 12,958 | 15,490 | 41,766 | 12 | 0 | 1 |
| ETH-USDT-SWAP | 14,944 | 14,471 | 12,351 | 41,766 | 12 | 0 | 1 |

Counts are informational. The approved feature allowlist and +/-14 bp label band remain frozen.

## DM5 development review

Selected tau **0.50** under the predeclared rule. All 68 fits completed under one configuration. Each swap covered 18 development folds and 16 holdout folds, including the partial December 2026 fold. The holdout artifact contains predictions only. Both Parquet hashes match the model manifest.

| Swap | Development rows | Holdout prediction rows | Log loss | Baseline | Hit rate at 0.45 | Counted trades at 0.45 |
|---|---:|---:|---:|---:|---:|---:|
| BTC-USDT-SWAP | 13,176 | 11,060 | 1.056058 | 1.102178 | 48.40% | 1,810 |
| ETH-USDT-SWAP | 13,176 | 11,060 | 1.059016 | 1.088857 | 48.36% | 3,406 |

The grid, informational returns and full hashes are in `runs/stage-1/direction-model-development-review.json`. Both prediction files and the original development diagnostics are in `runs/stage-1/direction-model/`. The suite passed 92 tests with two opt-in signal dataset checks skipped.

## DM5 verdict (2026-12-07)

Procedure PASS, economics FAIL; see `tasks/dm5-review.md`. Commit `68c8d11` is tagged `dm5-v1` and recorded in commit `d1f7a7f`. The model has real directional skill (about 50% hit rate vs about 33% to 38% random) but the gross 1h edge (+8.3 bp BTC, +2.3 bp ETH at tau 0.50) is below the 14 bp round trip, so net is negative at every qualifying tau before funding. Oguz chose path A: holdout stays unscored, DM5 artifacts stay unchanged (tag `dm5-v1`), and tau 0.50 is not frozen for holdout. Development round budget: 1 of 3 used.

## DM6 spec approved by Oguz (2026-12-07)

Oguz approved the DM6 amendments across `SPEC.md`, `SPEC-signal-dataset.md`, `SPEC-direction-model.md` and `SPEC-strategy-evaluation.md`, plus implementation slices `DM6.1` to `DM6.6` in `tasks/plan.md` and `tasks/todo.md`. Pinned DM6 spec revision commit: **`bc57ca0804dbd4d87b4f0105a864b01227e46aaa`** (`DM6.2+` manifests must reference this revision).

- **Approved decisions (2026-12-07):** (1) horizons `H in {1h, 4h, 8h}` (`1h` reproduces V1 Parquet byte-for-byte; `3` CatBoost configurations, `68` fits each, `label_end_utc < S - 24h` purge unchanged); (2) 1,000-seed coin flip `202612070000..202612070999` with per-`(seed, inst_id)` streams and strict `>= 951 / 1,000` exceedance; (3) `15`-candidate `(H, tau)` grid (`>= 200` non-overlapping development trades per swap) maximizing unweighted mean swap development `net_pf`, breaking ties by higher `tau` then longer `H`; (4) if Round 3 finishes as `ROUND_FAIL` or `INCONCLUSIVE`, do not score holdout and record `Stage 1 FAIL (development budget 3/3 exhausted)`; (5) point-in-time-only halt entry check (`[t_entry - 1h, t_entry)` masked/unavailable only, no lookahead into `[t_entry, t_entry + 1h)`), retaining halt-extended exits at first unmasked reference price (with `2022-12-18 08:00Z -> 20:00Z` test including `18:54Z` funding); (6) per-swap risk-adjusted buy-and-hold comparison (`risk_adjusted_return = total_net_bp / max_drawdown_bp` on identical hourly mark-to-market cumulative net bp curves in both development eligibility and holdout Stage 1 gates; `max_drawdown_bp == 0` with `total_net_bp > 0` is infinite/dominating; `total_net_bp <= 0` fails regardless of drawdown; closed-trade drawdown and raw `total_net_bp` retained as secondary/informational diagnostics).

## DM6.1 multi-horizon dataset checkpoint (2026-12-07)

Completed `DM6.1` in thin slices (`cf738ab` tests, `1750c7a` horizon and socket-level network-block guard). All five offline dataset builds ran network-blocked against `data/okx/snapshots/stage-0-first` (`41,779` rows per swap, `83,558` rows total per build). No file under `runs/stage-1/direction-model*`, `runs/stage-1/signal-dataset/`, `runs/stage-1/signal-dataset-replay/` or `data/okx/` changed (verified by full directory tree SHA-256 comparison). The suite passed `109 passed, 3 skipped` by default and `112 passed` (`0 skipped`) with `OKX_DATASET_CHECKPOINT=1`.

- **`1h` byte-for-byte proof (`runs/stage-1/signal-dataset-1h-verify`):** `dataset.parquet` SHA-256 `42593c9460587f3d8e5e4ed4abd12e5316589d796d0b6f6ebf63c99458bfeb69` (exact match with frozen V1) and `manifest.json` SHA-256 `66b6db4b4b30a0f369bd009b858cf6d2cdd86c09db421d0411db1c9238802f86` (exact match).
- **`4h` primary and replay (`runs/stage-1/signal-dataset-4h`, `runs/stage-1/signal-dataset-4h-replay`):** primary and replay match byte-for-byte; `manifest.json` SHA-256 `5e1fa834e41dd90889be376ef5d92f6233c1f688bb09265d7851dfce6808787c`, `dataset.parquet` SHA-256 `133392aa7a6bd20dbdcbb8bec91f63cdb35ddeec375a02bd95757e84f05fa658`.
- **`8h` primary and replay (`runs/stage-1/signal-dataset-8h`, `runs/stage-1/signal-dataset-8h-replay`):** primary and replay match byte-for-byte; `manifest.json` SHA-256 `c016288e9d6ed38779f566b0bb23260ec489f9f2ac708f74ce71997dd1ef9219`, `dataset.parquet` SHA-256 `4175068d36ba4763f31071b392b4c48142ca55b50f68fd5d614e4a72d302a448`.

| Horizon | Swap | Grid rows | Grid valid / masked / missing / window_end | Dev valid rows | Dev `long` (%) | Dev `short` (%) | Dev `no_trade` (%) |
|---|---|---:|---|---:|---:|---:|---:|
| `1h` | `BTC-USDT-SWAP` | 41,779 | `41,766 / 12 / 0 / 1` | 13,176 | `4,511` (`34.24%`) | `4,251` (`32.26%`) | `4,414` (`33.50%`) |
| `1h` | `ETH-USDT-SWAP` | 41,779 | `41,766 / 12 / 0 / 1` | 13,176 | `5,132` (`38.95%`) | `4,864` (`36.92%`) | `3,180` (`24.13%`) |
| `4h` | `BTC-USDT-SWAP` | 41,779 | `41,760 / 15 / 0 / 4` | 13,176 | `5,552` (`42.14%`) | `5,166` (`39.21%`) | `2,458` (`18.66%`) |
| `4h` | `ETH-USDT-SWAP` | 41,779 | `41,760 / 15 / 0 / 4` | 13,176 | `5,899` (`44.77%`) | `5,660` (`42.96%`) | `1,617` (`12.27%`) |
| `8h` | `BTC-USDT-SWAP` | 41,779 | `41,752 / 19 / 0 / 8` | 13,176 | `6,037` (`45.82%`) | `5,492` (`41.68%`) | `1,647` (`12.50%`) |
| `8h` | `ETH-USDT-SWAP` | 41,779 | `41,752 / 19 / 0 / 8` | 13,176 | `6,235` (`47.32%`) | `5,855` (`44.44%`) | `1,086` (`8.24%`) |

Class counts and shares above cover the development window `[2024-03-01 00:00, 2025-09-01 00:00) UTC` only (`0` masked, `0` missing_input, `0` window_end in development); holdout-period labels were neither read nor reported.

## DM6.2 multi-horizon direction-model checkpoint (2026-12-07)

`DM6.1` was approved (`agent_prompt_1.md`). Completed housekeeping (`ac8d6ed` ignoring `docs/coding_task/`), recorded the dated `label_end_utc > 2025-09-01 00:00 UTC` development-diagnostics boundary-exclusion clarification and pinned dataset hashes in `SPEC-direction-model.md` (`cc28aa5`), and implemented `DM6.2` (`9f900e6`).

- **`preflight` and runs:** `preflight` verified all three pinned datasets (`1h`, `4h`, `8h`; `83,558` rows each). The frozen `dm5-v1` `1h` export (`runs/stage-1/direction-model/`) was verified intact without rerunning. Network-blocked primary and replay runs completed for `4h` (`runs/stage-1/direction-model-4h`, `direction-model-4h-replay`) and `8h` (`runs/stage-1/direction-model-8h`, `direction-model-8h-replay`), each pinning `strategy_evaluation_spec_commit = bc57ca0804dbd4d87b4f0105a864b01227e46aaa`, completing `68 / 68` fits (`0` failed; `204` total fits across the `3` horizon configurations), and matching byte-for-byte between primary and replay on all four output files (`manifest.json`, `development.parquet`, `holdout.parquet`, `development_diagnostics.json`). Both `4h` and `8h` `holdout.parquet` schemas exclude `label`, `label_status` and `forward_return`.
- **`4h` SHA-256 (primary == replay):** `manifest.json` `7f86368f3ae3462fb9412a1efc9a1dfb0ff9b6736e5926828924634fb5b4ddf7`, `development.parquet` `91857b8acce96268742337fd0e404579c79196c834cee81652c84c9ad422bc0a`, `holdout.parquet` `ac64206cf87c9a20204050832086a4732f60d652a508e964c8e33b1b045c344a`, `development_diagnostics.json` `50e671458fe94059441c688e5d63db5157f0080bb0251b4938344c21cdb90b02`.
- **`8h` SHA-256 (primary == replay):** `manifest.json` `57c81f941f8cdd00f989556ad224a95715e70e2b8343feb10a1ea3aea88a4e34`, `development.parquet` `699d54d9dcc613488fff28d83df04dcd47c7d978e1bdaa3f32f7442b85d58366`, `holdout.parquet` `cb93ac02a7bc8ae13435a3371c3352e8114fbae7b601102eb1b447f5563cbe5b`, `development_diagnostics.json` `4f38e2619b5e2941a13bbd2432b394cba8286b79423d743527415cdc73ac2e91`.

| Horizon | Swap | Purged / fold | Dev train min..max | Holdout train min..max | Excluded boundary | Log loss vs baseline | Hit rate at `0.45` | Counted trades at `0.45` (`coverage`) |
|---|---|---:|---:|---:|---:|---|---:|---:|
| `1h` (`dm5-v1`) | `BTC-USDT-SWAP` | 25 | `17,506..29,938` | `30,682..41,626` | 0 | `1.056058` vs `1.102178` | `48.40%` | `1,810` (`13.74%`) |
| `1h` (`dm5-v1`) | `ETH-USDT-SWAP` | 25 | `17,506..29,938` | `30,682..41,626` | 0 | `1.059016` vs `1.088857` | `48.36%` | `3,406` (`25.85%`) |
| `4h` | `BTC-USDT-SWAP` | 28 | `17,500..29,932` | `30,676..41,620` | 3 | `1.024665` vs `1.047758` | `47.12%` | `5,811` (`44.11%`) |
| `4h` | `ETH-USDT-SWAP` | 28 | `17,500..29,932` | `30,676..41,620` | 3 | `0.972633` vs `0.988356` | `48.34%` | `8,972` (`68.11%`) |
| `8h` | `BTC-USDT-SWAP` | 32 | `17,492..29,924` | `30,668..41,612` | 7 | `0.969867` vs `0.987526` | `48.22%` | `9,079` (`68.94%`) |
| `8h` | `ETH-USDT-SWAP` | 32 | `17,492..29,924` | `30,668..41,612` | 7 | `0.914454` vs `0.926490` | `48.77%` | `12,030` (`91.35%`) |

Diagnostics above are informational classification metrics only (`18` development folds, `13,176` prediction rows/swap, `16` holdout folds, `11,060` label-free prediction rows/swap; no threshold selection, PnL engine or holdout scoring has run). All 11 protected artifact trees matched before and after `DM6.2`. Suite passed `116 passed, 3 skipped` by default and `119 passed, 0 skipped` with `OKX_DATASET_CHECKPOINT=1`.

## DM6.3 and DM6.4 synthetic strategy-evaluation checkpoint (2026-12-07)

`DM6.2` was approved (`agent_prompt_2.md`), pinning the three prediction artifact directories (`1h` `runs/stage-1/direction-model`, `4h` `runs/stage-1/direction-model-4h`, `8h` `runs/stage-1/direction-model-8h`) for `DM6.5`. Implemented `DM6.3` (`7959946`) and `DM6.4` (`02511c8`) under `src/okx_lab/strategy_evaluation/` and `tests/strategy_evaluation/` using **synthetic fixtures only** (zero real predictions, real candles or real funding read or executed; no `score-holdout` command built):

- **PnL engine and structural holdout wall (`engine.py`):** reuses `okx_lab.direction_model.decisions.decide` at each candidate `tau` with point-in-time availability (`range_fraction_1h is not None` and unmasked `[t_entry - 1h, t_entry)`), never reads `label` or `forward_return`, enforces non-overlapping `H`-hour `1x` unit-notional holds (`7 bp` per fill, `14 bp` round trip), attributes actual-time realized funding in `(entry_utc, actual_exit_utc]` using exact `Decimal` and `Fraction` arithmetic, delays halt-trapped exits to the first unmasked reference price (verified on the `2022-12-18 08:00Z -> 20:00Z` fixture including `18:54Z` funding), and structurally strips all post-`2025-09-01 00:00 UTC` candles (`open_time >= 2025-09-01 00:00 UTC`) and funding (`settlement_time > 2025-09-01 00:00 UTC`) before constructing `PhaseMarketData` while also raising on any lookup or row crossing the wall.
- **Metrics, benchmarks and 15-candidate selector (`metrics.py`, `benchmarks.py`, `selection.py`, `__main__.py`):** implements identical hourly mark-to-market `max_drawdown_bp` and `risk_adjusted_return = total_net_bp / max_drawdown_bp` for both the model and funded long buy-and-hold (retaining `closed_trade_max_drawdown_bp`, raw `total_net_bp` and labeled `maker_sensitivity` as secondary/informational diagnostics), deterministic 1,000-seed coin flip (`202612070000..202612070999`, per-`(seed, inst_id)` SHA-256 RNG streams, strict `>= 951 / 1,000` exceedance), 15-candidate `(H, tau)` exact-`Fraction` unweighted-mean `net_pf` selection (`>= 200` trades/swap floor, tie-break higher `tau` then longer `H`, `ELIGIBLE` vs `DM6_ROUND_FAIL` vs `INCONCLUSIVE`), and the development-only CLI `evaluate-development`.
- **Verification:** all 15 protected artifact trees matched before and after `DM6.3` + `DM6.4`. Suite passed `134 passed, 3 skipped` by default and `137 passed, 0 skipped` with `OKX_DATASET_CHECKPOINT=1`.

## DM6.5 development strategy-evaluation review (Round 2 of 3, 2026-12-07)

`DM6.3` and `DM6.4` were approved with pre-run additions (`agent_prompt_3.md`, `agent_prompt_3_addendum.md`): added the exact `2025-09-01T00:00:00Z` wall-boundary settlement test (`7f7442d`), combined coin-flip distribution reporting (`b6c06b7`), real-data preflight checks and atomic directory export (`a7b6b22`), and common-denominator scaled-integer acceleration with 2,000-trade exact equivalence proofs and stderr progress logging (`c25d54f`).

Ran network-blocked `python -m okx_lab.strategy_evaluation evaluate-development` against `data/okx/snapshots/stage-0-first` (`code_revision = c25d54f1fa8ad195e670e957dee4b98b5991c984`, `strategy_evaluation_spec_commit = bc57ca0804dbd4d87b4f0105a864b01227e46aaa`) to `runs/stage-1/strategy-evaluation-dev/development_evaluation.json` (`2026-12-07T16:53:52.579Z` to `2026-12-07T17:08:53.335Z`, `897.6s` internal elapsed) and offline replay to `runs/stage-1/strategy-evaluation-dev-replay/development_evaluation.json` (`2026-12-07T16:53:52.579Z` to `2026-12-07T17:08:56.620Z`, `900.9s` internal elapsed). Primary and replay JSON files (`361,280` bytes) matched byte-for-byte with SHA-256 **`bdadf674d322baeb5fce599a92a2ad1c413b0e183b62a0b37678accc2043d449`**.

- **Preflight (`passed = true`):** `decision_reproduction` reproduced `26,352 / 26,352` development decisions (`0` mismatches) at `tau = 0.45` across `1h`, `4h` and `8h`; `market_slice_facts` confirmed `0` masked hours and `1,647` funding settlements per swap in `(2024-03-01T00:00:00Z, 2025-09-01T00:00:00Z]` (including `2025-09-01T00:00:00Z`, with zero post-wall candles or funding loaded); `price_invariant` verified `|gross_price_bp - 10_000 * s * forward_return| <= 1e-9 bp` across all `40,761` executed non-halt trades (`18,120` on `1h`, `13,462` on `4h`, `9,179` on `8h`, `0` mismatches).
- **Cost assumptions (applied to every model, buy-and-hold and coin-flip figure below unless labeled maker sensitivity):** `5 bp` taker fee/fill + `2 bp` adverse slippage/fill (`14 bp` round trip), actual realized funding in `(entry_utc, actual_exit_utc]`, `1x` fixed unit notional per trade.
- **Funded long buy-and-hold (`[2024-03-01T00:00:00Z, 2025-09-01T00:00:00Z]`, `1,647` settlements/swap):**
  - `BTC-USDT-SWAP`: price `+7,686.45 bp`, funding `-1,271.81 bp`, cost `14.00 bp`, net `+6,400.64 bp`, hourly MTM max drawdown `5,570.75 bp`, `risk_adjusted_return = 1.148974`.
  - `ETH-USDT-SWAP`: price `+3,135.49 bp`, funding `-1,326.59 bp`, cost `14.00 bp`, net `+1,794.90 bp`, hourly MTM max drawdown `8,887.44 bp`, `risk_adjusted_return = 0.201959`.
  - Combined: net `+8,195.55 bp` (equal-weight swap mean `+4,097.77 bp`), hourly MTM max drawdown `13,441.09 bp`, `risk_adjusted_return = 0.609738`.
- **15-candidate selection and Round 2 of 3 verdict (`DM6_ROUND_FAIL`):**
  - `10` of `15` candidates met the `>= 200` non-overlapping development trades per swap floor (`tau in {0.40, 0.45, 0.50}` for `1h` and `4h`; `tau in {0.40, 0.45, 0.50, 0.55}` for `8h`). Every qualifying candidate had `net_pf < 1.0` and `total_net_bp < 0` on both swaps under `14 bp` taker execution plus funding.
  - Selected candidate (`selection_status = SELECTED`): **`(H*, tau*) = (8h, 0.55)`** with `unweighted_mean_swap_net_pf = 0.951258`:
    - `BTC-USDT-SWAP`: `292` trades, `net_pf = 0.972852`, `total_net_bp = -514.50 bp`, `mean_net_bp = -1.7620 bp`, hourly MTM `max_drawdown_bp = 3,768.79 bp` (closed-trade `3,670.05 bp`), `risk_adjusted_return = -0.136516`, `positive_fold_share = 0.3889` (`7/18`), coin-flip percentile `87.6%` (`876/1,000`).
    - `ETH-USDT-SWAP`: `375` trades, `net_pf = 0.929664`, `total_net_bp = -2,356.78 bp`, `mean_net_bp = -6.2848 bp`, hourly MTM `max_drawdown_bp = 6,856.06 bp` (closed-trade `6,718.26 bp`), `risk_adjusted_return = -0.343752`, `positive_fold_share = 0.4444` (`8/18`), coin-flip percentile `73.7%` (`737/1,000`).
    - Combined (`667` trades): `net_pf = 0.945267`, `total_net_bp = -2,871.28 bp`, hourly MTM `max_drawdown_bp = 9,947.17 bp` (closed-trade `9,790.54 bp`), `risk_adjusted_return = -0.288653`, combined coin-flip percentile `87.3%` (`873/1,000`).
  - Per-swap eligibility gates on `(8h, 0.55)`: BTC failed all three (`net_pf_above_1_2 = false`, `beats_buy_and_hold_risk_adjusted = false`, `exceeds_coin_flip_p95 = false`); ETH failed all three (`net_pf_above_1_2 = false`, `beats_buy_and_hold_risk_adjusted = false`, `exceeds_coin_flip_p95 = false`).
  - Verdict: **`eligibility_status = DM6_ROUND_FAIL`**. Development round budget used: **2 of 3** (`1` round remaining). Holdout remains **UNSCORED**, `(8h, 0.55)` is **NOT** frozen for holdout, and no `score-holdout` command exists or has run.
  - Informational maker sensitivity (`2 bp` maker fee + `2 bp` slippage = `8 bp` round trip; unvalidated without historical L2 order-book depth, excluded from selection and all gates) on `(8h, 0.55)`: BTC `net_pf = 1.068344` (`+1,237.50 bp`), ETH `net_pf = 0.996707` (`-106.78 bp`), combined `net_pf = 1.022375` (`+1,130.72 bp`).
- **Integrity:** all 15 protected artifact directory/file trees matched their pre-run SHA-256 digests exactly. Suite passed `142 passed, 3 skipped` by default and `145 passed, 0 skipped` with `OKX_DATASET_CHECKPOINT=1`.
- **Independent review verification (2026-12-07, `agent_prompt_4.md`):** Round 2 `DM6_ROUND_FAIL` verified by an independent float recomputation from raw candles, funding, predictions and `range_fraction_1h` (reproducing trade counts, net PF to 6 decimals and total net bp to `0.01 bp` on both swaps across `(8h, 0.55)`, `(4h, 0.50)` and `(1h, 0.45)`, and confirming buy-and-hold within `1 bp` per component). **Decision by Oguz (2026-12-07):** approved spending final development Round 3 of 3 (`DM7`) on new feature families from `stage-0-first` only (`<= 168h` lookback), keeping horizons, CatBoost configuration, splits, purge, PnL engine, costs, benchmarks, seeds, selection rule and gates fixed; if Round 3 fails, Stage 1 is `FAIL` and the holdout is never scored.

## DM7 spec approved by Oguz (2026-12-07)

Oguz approved the Round 3 (`DM7`) amendments (`DM7 approved by Oguz (2026-12-07)`) across `SPEC.md`, `SPEC-signal-dataset.md`, `SPEC-direction-model.md`, `SPEC-strategy-evaluation.md`, `tasks/plan.md` and `tasks/todo.md` as drafted. Pinned DM7 spec revision commit: **`a7a36cf2be467ec031514c0340516ac372d56eec`** (`DM7.2+` manifests must reference this revision).

- **Approved decisions (2026-12-07):** (1) keep all `11` new features (`23` total in Schema Version 2, `schema_version = 2`): positions `1..12` preserve the exact V1 manifest/Parquet order, followed by positions `13..23` (`funding_rate_mean_3`, `funding_rate_mean_21`, `funding_rate_change_1`, `funding_rate_zscore_21`, `return_72h`, `return_168h`, `close_position_168h`, `realized_volatility_168h`, `volatility_ratio_24h_168h`, `other_swap_return_4h`, `return_spread_24h`); (2) `funding_rate_zscore_21 = (r[-1] - mean(r[-21:])) / pstdev(r[-21:])` over the inclusive 21-settlement window with population `pstdev` (`null` when `pstdev == 0`); (3) `close_position_168h` uses the `168` consecutive 1H bars `t - 167 .. t`; (4) keep the strict purge `label_end_utc < S - 24h` unchanged (the purge prevents label-interval overlap between training rows and the evaluation fold; backward feature lookbacks read only bars that close before `decision_utc`, creating no lookahead even when those bars lie inside older training labels); (5) output directories `runs/stage-1/signal-dataset-v2-{1h,4h,8h}`, `runs/stage-1/direction-model-v2-{1h,4h,8h}` and `runs/stage-1/strategy-evaluation-dm7-dev` (each with a `-replay` sibling), under the predeclared anti-snooping one-shot rule and terminal Round 3 rule (`Stage 1 FAIL (development budget 3/3 exhausted)` on `DM7_ROUND_FAIL` or `INCONCLUSIVE`, holdout never scored).

## DM7.1 Schema Version 2 multi-horizon dataset checkpoint (2026-12-07)

Implemented `DM7.1` (`d15b851`) in `src/okx_lab/signal_dataset/` and `tests/signal_dataset/`, adding `--schema-version {1, 2}` (default `1`) and the 23-feature Schema Version 2 (`schema_version = 2`) allowlist (`12` V1 features in exact order followed by `11` new `<= 168h` features). Built and offline-replayed all three v2 horizons network-blocked against `data/okx/snapshots/stage-0-first` (`41,779` rows per swap, `83,558` rows total per build):

- **`1h` v2 primary == replay (`runs/stage-1/signal-dataset-v2-1h{,-replay}`):** `manifest.json` SHA-256 `4d55edb43633ff2bdb9a60926100b85b90952541ad3d20b7f897b95f926ee5c8`, `dataset.parquet` SHA-256 `b4fc0cfea52d34fc7c5e345061bdfcd556b3d35c28d8ef4084137cfd928e6716`.
- **`4h` v2 primary == replay (`runs/stage-1/signal-dataset-v2-4h{,-replay}`):** `manifest.json` SHA-256 `e8d0de5796630c428478612561ca7148a9b30f4de85f71f8c251ff50c712e4bc`, `dataset.parquet` SHA-256 `53200245c44ff9e14e0dbd8da9bb3bb9b14635f03fde20265b58455dc3edd39a`.
- **`8h` v2 primary == replay (`runs/stage-1/signal-dataset-v2-8h{,-replay}`):** `manifest.json` SHA-256 `1158eed63d79882ace2bbe6d57188ca82ff6d0db093e6a8bb2de93bdcfe9fe4c`, `dataset.parquet` SHA-256 `4af862520b3c0e3e924c226f677a013c9ba740f6ae52c5ca7792c9007be03505`.
- **Parity and null checks:** for every horizon `H in {1h, 4h, 8h}`, projecting `dataset.parquet` onto the 19 V1 columns (`inst_id`, `bar_open_utc`, `decision_utc`, the 12 V1 features, `label_end_utc`, `label_status`, `label`, `forward_return`) equals the frozen V1/DM6 dataset identically (`41,766 / 12 / 0 / 1` for `1h`, `41,760 / 15 / 0 / 4` for `4h`, `41,752 / 19 / 0 / 8` for `8h`). Training-pool (`< 2024-03-01`) start, masked-halt (`11` rows) and unmasked post-halt warm-up null counts matched the predicted table to the exact row across all 11 new features on both swaps (`27, 171, 19, 171, 155, 347, 345, 347, 347, 19, 59`). In the development window (`[2024-03-01, 2025-09-01)`, `13,176` rows/swap), 10 of 11 new features have `0` nulls, while `funding_rate_zscore_21` has `88` nulls (`11 x 8h` settlement windows) on BTC and `216` nulls (`27 x 8h` settlement windows) on ETH where 21 consecutive OKX funding settlements clamped to the exact `+0.0001` (`+1 bp`) baseline deadband rate (`pstdev == 0 -> null`, handled natively by CatBoost `nan_mode = Min`). Recomputed features at 205 truncated-input cutoffs (`200` random + `5` Dec 18 halt/delayed-settlement cutoffs) matched all 23 exported columns identically.
- **Integrity:** all 17 protected artifact directory/file trees matched their pre-run SHA-256 digests. Suite passed `153 passed, 4 skipped` by default and `157 passed, 0 skipped` with `OKX_DATASET_CHECKPOINT=1`.
- **DM7.1 checkpoint approved (2026-12-08, `agent_prompt_6.md`):** independent float recomputation verified all 11 new features within `2.2e-10` relative error and confirmed null patterns (including exact `Decimal` zero-`pstdev` nulls) across every pre-`2025-09-01` row on both swaps. Pinned Schema Version 2 dataset SHA-256 pairs (`manifest.json` / `dataset.parquet`): `1h` `4d55edb43633ff2bdb9a60926100b85b90952541ad3d20b7f897b95f926ee5c8` / `b4fc0cfea52d34fc7c5e345061bdfcd556b3d35c28d8ef4084137cfd928e6716`; `4h` `e8d0de5796630c428478612561ca7148a9b30f4de85f71f8c251ff50c712e4bc` / `53200245c44ff9e14e0dbd8da9bb3bb9b14635f03fde20265b58455dc3edd39a`; `8h` `1158eed63d79882ace2bbe6d57188ca82ff6d0db093e6a8bb2de93bdcfe9fe4c` / `4af862520b3c0e3e924c226f677a013c9ba740f6ae52c5ca7792c9007be03505`.

## DM7.2 Schema Version 2 multi-horizon direction-model checkpoint (2026-12-08)

Pinned the approved Schema Version 2 dataset digests in `SPEC-direction-model.md` (`85cdb26`), committed the `DM7.2` test suite first in a separate commit (`18293b6`), and implemented `DM7.2` in `src/okx_lab/direction_model/` (`0613d3a`). Verified `preflight` across all three v2 datasets (`83,558` rows each) and executed network-blocked primary (`2026-12-08T05:27:11.998Z` to `2026-12-08T05:57:37.749Z`) and offline replay (`2026-12-08T05:57:37.780Z` to `2026-12-08T06:30:39.642Z`) runs at `code_revision = 0613d3a...` referencing `strategy_evaluation_spec_commit = a7a36cf2be467ec031514c0340516ac372d56eec`:

- **`1h` v2 (`runs/stage-1/direction-model-v2-1h{,-replay}`, primary == replay):** `manifest.json` `74280c9b8dcdcf227cfa226bc6eca78245dabe5af269134caac3eb829df94fb0`, `development.parquet` `fc3adc047e62b4710ac500e2b9c31b288a91a44cddda464db81682922b55459c`, `holdout.parquet` `27f0725f1d2174ace29846f1b0fa17ce32da4b68f4ae1406df82bf172294b543`.
- **`4h` v2 (`runs/stage-1/direction-model-v2-4h{,-replay}`, primary == replay):** `manifest.json` `dd6e5527763c882016187c953ba555c82eba6ca0a5fa7016e287867c95a0ce80`, `development.parquet` `2b2ffc2a82bc72479dc1b6de84b62160cd98f2965aaca05b6bd546bd48497d98`, `holdout.parquet` `dae60637cda125e063b32fbd554f0a68e2ce8009bc7a4077b794961e665e2966`.
- **`8h` v2 (`runs/stage-1/direction-model-v2-8h{,-replay}`, primary == replay):** `manifest.json` `8697f42567ac0890b9c5a76e87081faf776b35da13d0aad2ab58144ec4eb7935`, `development.parquet` `3b91632053147eaf1a0dd1bc430295d0adf215e66fac67b33c3f965b6c832294`, `holdout.parquet` `af23b5b2f6dfce6d62f63a039478cd360a69bde5f3791cdf2f79c3e1731ca45c`.
- **Fits, purge parity, schemas and anti-snooping:** each horizon completed `68/68` fits (`0` failed; `3` Round 3 configurations, `204` fits total) using the exact 23 ordered v2 features and unchanged CatBoost 1.2.8 parameters (`random_seed = 20261206`). Fold-by-fold `purged_rows` (`25` for `1h`, `28` for `4h`, `32` for `8h`), `training_rows` (`17,506..29,938` / `30,682..41,626` for `1h`; `17,500..29,932` / `30,676..41,620` for `4h`; `17,492..29,924` / `30,668..41,612` for `8h`), `prediction_rows` (`26,352` development = `13,176`/swap; `22,120` holdout = `11,060`/swap) and `training_label_end_max` matched the frozen v1 runs across all `68` fits per horizon. Every `holdout.parquet` contains the 10 label-free columns only (`label`, `label_status` and `forward_return` absent; zero holdout outcomes read). Under the Round 3 anti-snooping rule, `development_diagnostics.json` was suppressed (`development_diagnostics = null`), and zero feature importances, SHAP values, classification metrics or PnL numbers were computed or inspected.
- **Integrity:** all 23 protected artifact directory/file trees (including the six v2 dataset directories) matched their pre-run SHA-256 digests. Suite passed `156 passed, 4 skipped` by default and `160 passed, 0 skipped` with `OKX_DATASET_CHECKPOINT=1`.
- **DM7.2 checkpoint approved (2026-12-08, `agent_prompt_7.md`):** verified commit order (`18293b6` tests before `0613d3a` implementation), byte-identical primary/replay artifacts, 23-feature manifest order, 68-fold purge/row parity with v1, 10-column label-free `holdout.parquet`, and distinct v2 development probabilities with zero metrics computed. Pinned Round 3 prediction SHA-256 triplets (`manifest.json` / `development.parquet` / `holdout.parquet`): `1h` `74280c9b8dcdcf227cfa226bc6eca78245dabe5af269134caac3eb829df94fb0` / `fc3adc047e62b4710ac500e2b9c31b288a91a44cddda464db81682922b55459c` / `27f0725f1d2174ace29846f1b0fa17ce32da4b68f4ae1406df82bf172294b543`; `4h` `dd6e5527763c882016187c953ba555c82eba6ca0a5fa7016e287867c95a0ce80` / `2b2ffc2a82bc72479dc1b6de84b62160cd98f2965aaca05b6bd546bd48497d98` / `dae60637cda125e063b32fbd554f0a68e2ce8009bc7a4077b794961e665e2966`; `8h` `8697f42567ac0890b9c5a76e87081faf776b35da13d0aad2ab58144ec4eb7935` / `3b91632053147eaf1a0dd1bc430295d0adf215e66fac67b33c3f965b6c832294` / `af23b5b2f6dfce6d62f63a039478cd360a69bde5f3791cdf2f79c3e1731ca45c`.

## Next step

All research stages closed FAIL. Awaiting Oguz's decision on publishing the repo. No further experiments.

## DM7.3 final development strategy evaluation (2026-12-11)

- DM7.2 approval and v2 prediction pins were committed in `19d989b`. Tests in `0af68fd` precede implementation in `0c6697c`. The default suite finished with `159 passed, 4 skipped`.
- Standalone network-blocked preflight passed from `2026-12-11T13:43:27.434Z` to `2026-12-11T13:43:47.230Z`. The primary ran once from `2026-12-11T13:45:17.217Z` to `2026-12-11T14:08:53.279Z`. The offline replay ran once from `2026-12-11T13:45:17.225Z` to `2026-12-11T14:09:02.251Z`. Both ran at `3317be14094558ed858c8d58c58296d435ce2c73` with spec `a7a36cf2be467ec031514c0340516ac372d56eec`.
- The two `development_evaluation.json` files in `runs/stage-1/strategy-evaluation-dm7-dev` and `runs/stage-1/strategy-evaluation-dm7-dev-replay` match byte for byte (`398,730` bytes, SHA-256 `8c95bdb739a1c42f7a8c7a24a7d3e2c9fd020c6c9dc539cd92a808bc98b4a070`). Decision reproduction and the trade-price invariant had zero mismatches. All 29 protected artifact checksums matched before and after the run, including the six v2 model directories.
- Ten of 15 cells qualified. `(8h, 0.55)` had the highest mean swap net PF (`0.956988`). BTC had `280` trades, net PF `0.927302`, net `-1,386.46 bp`, net/drawdown `-0.466080` versus buy-and-hold `+1.148974`, and beat `771/1,000` coin-flip seeds. ETH had `410` trades, net PF `0.986673`, net `-483.23 bp`, net/drawdown `-0.095391` versus `+0.201959`, and beat `862/1,000` seeds. Both swaps missed the net PF, funded buy-and-hold, and coin-flip gates.
- `development_round = 3`, `eligibility_status = "DM7_ROUND_FAIL"`, and `stage1_terminal_verdict = "Stage 1 FAIL (development budget 3/3 exhausted)"`. Evaluation left the holdout predictions and claim unopened. No holdout labels or outcomes were decoded or scored.

### Independent verification and closeout (2026-12-11)

- In `docs/coding_task/agent_prompt_8.md`, the reviewer accepted the terminal verdict and confirmed tests `0af68fd` preceded implementation `0c6697c`. The reviewer found a clean tree and reran `pytest -q` (`159 passed, 4 skipped`). Both concurrent offline runs matched the recorded SHA-256, and all pinned v2 prediction artifact digests matched for primary and replay.
- Independent float recomputation of all 30 development swap-cells matched trade counts exactly, gross PF to six decimals, and net PnL to `1e-10 bp` after adding reported funding. Buy-and-hold matched Round 2 at `+6,400.64 bp` BTC and `+1,794.90 bp` ETH.
- The selected `(8h, 0.55)` cell led the ten qualifying cells at mean swap net PF `0.956988`. The runner-up `(4h, 0.50)` scored `0.921366`. The selected gross PF (`1.149` BTC and `1.158` ETH, rounded) fell below the `1.2` net PF gate even before costs. The 200-trade floor and the informational status of maker sensitivity governed the review.

## Cancelled work and open decisions

- **Cancelled:** Stage 2 NautilusTrader backtest, Stage 3 OKX demo A/B, and Stage 4 live allocation.
- **Cancelled:** OKX account region decision (EEA vs global), which affects available perps and demo features.
- **Cancelled:** News source for Stage 3 (CryptoPanic / RSS / X).
- **Cancelled:** 24/7 host for Stage 3+ (Mac Mini M4 vs VPS).

## Notes

### Stage 1c approved (2026-12-13)

Stage 1c funding carry is **approved by Oguz (2026-12-13)** as the final hypothesis. Decisions: default fees are spot 10 bp and perpetual 5 bp plus 2 bp slippage per fill; hurdle is 5%; reset is deterministic at +50% for 1x and +20% for 3x; holdout is claimed at most once only after all gates and chat approval. The prior Stage 1b terminal stop is historical and reopening is approved.

Approved spec commit: `6da335f60af60ebcff0909122d5d35bb01965b34`.

FC2 pin (2026-12-13): the frozen BTC-USDT-SWAP and ETH-USDT-SWAP instrument responses have no maintenance-margin tier or `mmr` field. Use conservative `mmr = 1%` for both swaps, as the fallback specified in `SPEC-funding-carry.md`. FC1 applied the perpetual mask to spot candles because the carry requires both legs; spot source rows were retained and the 11 masked hours are consumer availability masks, not a claim that spot was absent.

### FC1 spot data checkpoint (2026-12-13)

FC1 tests-first commit: `17b99f4`. Implementation commits: `1ad200b` and `6108e86`, with fix `99ffbad` and CLI/mask fix `09f1ecc`. Public unsigned OKX spot acquisition completed into `data/okx/snapshots/stage-0-spot`; offline verification passed at `runs/stage-1c/spot-verify.json`. Manifest SHA-256 is `b8fd1bfb6c899623679bf957d3638feffe0a68a6a14bc4305d4200aa1407ebd8`. Row counts are `41,779` for BTC-USDT and `41,779` for ETH-USDT. Each has `11` masked hours and `0` missing hours, matching the perpetual December 2022 halt mask. Full suite: `229 passed, 4 skipped`. No carry PnL, basis statistic, or funding statistic was computed.

### FC2 and FC3 synthetic checkpoint (2026-12-13)

FC2 and FC3 approved by the reviewer in `agent_prompt_23.md` (2026-12-13). Oguz authorized FC4's single offline development run, followed by one replay. Holdout scoring remains unauthorized.

### FC4 development result (2026-12-15)

At approved code commit `a8ef7cc`, offline preflight passed. The primary ran 15:33:49.272735 to 15:34:45.546258 UTC; the replay ran 15:35:10.751993 to 15:36:05.252122 UTC. Both `development_evaluation.json` files are byte-identical, SHA-256 `5869c18a2059e86b0c0d6429e024496d0f6e7a7ce9a04db925ef71cefc3f714d`. The selected R1 cell is `R1:0.0001`; the verdict candidate is `R0`, with `Stage 1c FAIL` and failing gates `BTC:hurdle`, `ETH:hurdle`. No liquidation was reported. The 3x results are informational only. The 343 protected pre-existing files matched before and after (aggregate SHA-256 `44a4b5c18e21e986fe1b00cb4c3f15e0aa0feee9958e813e4a47566dfb7aed62`). Full `pytest -q`: `255 passed, 5 skipped`. Holdout remains unopened.

### Stage 1c closed FAIL (2026-12-15)

Independent review in `agent_prompt_24.md` accepted FC4 and the terminal verdict. R0 at 1x returned 2.95% annualized on BTC and 2.62% on ETH, below the 5% hurdle on each pair. The informational 3x sensitivity returned 4.05% on BTC and 3.16% on ETH. A small R1:0.0001 decision-boundary difference in the independent recomputation did not affect the candidate or verdict; no further investigation or experiment is authorized. The holdout remains unread.

Prompt 22 review correction: tests-first commits `06ff42e` and `3396946` precede implementation `6a59b27`. G1-G5 fail on `8029958` in a scratch worktree and pass with the new segment-aware MTM, 240-hour random phase for 241 rows, shared two-pair verdict with R0 fallback, both 1x and 3x rule reports, and synthetic snapshot CLI evaluation. The 31,000-row, two-pair, 50-seed slow test completed in 43.70s. The remaining default full suite passed with 254 tests, 4 skips and 2 slow deselections. No real-data evaluation was run; FC4 still awaits review.

Tests-first final fixtures: `78aeebd`; final implementation: `f113f98`. The final engine includes reset-aware MTM, exact random placement, pure two-pair verdict logic, 3x reporting, deterministic string reports, and injectable CLI snapshot/hash checks. A 31,000-row synthetic benchmark covering R0, three R1 cells, and 50 baselines completed in `26.636s`. Full suite: `249 passed, 5 skipped`. No real-data computation, network call, PnL, basis, or funding statistic was performed.
- Gate before any Jev spend: Stage 1 must show profit factor > 1.2 out of sample over >= 12 months net of fees, funding and slippage.

## Stage 1b pre-registration (2026-12-11)

- The reopening authorizes documentation only. Drafted two own-return momentum rules, two symmetric volatility-scaled barriers with different deadlines, and three probability thresholds for 12 development cells. The draft fixes the Stage 1 conventions to reuse, the per-swap unfiltered-primary gate and the two-round maximum. See [spec](SPEC-meta-labeling.md) and [slice plan](tasks/plan.md#stage-1b-meta-labeling-plan).
- The specification and plan were prepared without opening market or holdout artifacts or computing results. No code or tests were written, and no datasets or runs were produced. The draft was subsequently reviewed in `agent_prompt_12.md`.
- **Approved by Oguz in chat on 2026-12-11.** The amendment uses the exact post-purge training base rate `b = n_tp / n_train` plus `delta in {0.00, 0.05, 0.10}`, with inclusive exact comparison, per-fit manifest counts and base rate, and higher `delta` as the first tie-break. The grid stays at 12 cells.
- **ML1 implementation.** Tests in `8524347` preceded the phase-scoped loader and primary rules in `cb8b98a`. The focused suite passed all 16 synthetic cases for pinned provenance, the development wall, v2 feature order, both rules and future perturbations. Default full suite: `175 passed, 4 skipped`.
- **ML2 implementation.** Tests in `cdcd927` preceded the shared barrier resolver in `6e88339`. The focused ML1/ML2 suite passed 45 synthetic cases covering all fills, actual label end, hold limits, masks and the phase wall. Default full suite: `204 passed, 4 skipped`. No real snapshot series or holdout files were opened. No model was fitted. See `docs/coding_task/agent_result_12.md`.
- **ML3 implementation.** Reviewer prompt 13 approved ML2. Test commit `f9d4e87` preceded `6f6a531` and covers one-pass feature parity, the frozen binary model, actual label-end purge, exact relative cut-off and missing-class refusal. The focused synthetic suite passed all 57 tests. Default full suite: `216 passed, 4 skipped`.
- **One-pass parity and timing.** The v2 table built all 60,000 decision rows across two synthetic 30,000-hour histories in 235.529 seconds. Eight oracle cutoffs took 2.734 seconds and matched all 16 swap rows exactly.
- **ML4 implementation.** Tests `4a8c622` and `fdbe8eb` preceded variable-exit execution, exact gates and selection, and development CLI claim and replay guards in `dbff11c`. The focused suite passed all 67 tests. Default full suite: `226 passed, 4 skipped`. No real snapshot series or holdout files were opened, and no real-data fitting, preflight or evaluation occurred. See `docs/coding_task/agent_result_13.md`.
- **ML4 checkpoint approved (2026-12-11).** The reviewer verified strict actual-end purge, exact per-fit base rates, stage gates and tie-breaks, separate primary book, and stable replay and refusal paths. Independent default suite: `226 passed, 4 skipped`. ML5 is authorized for one primary with a sequential replay. Preserve claims and failure logs for any failed attempt and stop for review. A published performance report is final.
- **ML5 report preparation.** Test commit `7493632` preceded `ee99456`, which adds gross PF, funding and the four exit counts to the saved development report from the same executed trades. The full suite passed with `227 passed, 4 skipped`. The sequential local runner was ready at that checkpoint.

### ML5 Round 1 result and closeout (2026-12-11)

- **Run.** The offline preflight and one primary plus sequential replay succeeded at code `eaf0345` and spec `0140b78`. Byte-identical reports have SHA-256 `1921cbd322053d5d1c49535c8c1f2814db47dbdebc697e5a5d73a00d39dee793`. All 31 protected paths matched before and after and on the closeout rehash. The default suite passed with 227 tests and 4 skips.

| Run | Start UTC | End UTC |
| --- | --- | --- |
| Preflight | 16:01:39.921Z | 16:01:52.873Z |
| Primary | 16:07:42.260Z | 16:47:35.766Z |
| Replay | 16:47:35.766Z | 17:27:33.794Z |

All 12 cells qualified. The selected `momentum_24h / symmetric_24h / delta 0.10` led with mean swap net PF 0.839647.

| Gate | BTC-USDT-SWAP | ETH-USDT-SWAP |
| --- | --- | --- |
| Net PF > 1.20 | FAIL (0.602492) | FAIL (1.076802) |
| Positive net bp and net/drawdown > funded buy-and-hold | FAIL (-6,029.05 bp, -0.887685 vs 1.148974) | PASS (+1,303.85 bp, 0.417046 vs 0.201959) |
| At least 951 of 1,000 coin-flip seeds strictly beaten | FAIL (69) | FAIL (943) |
| Net PF > unfiltered primary | FAIL (0.602492 vs 0.668562) | PASS (1.076802 vs 0.769001) |

**Verdict.** The reviewer verified ML5 in `agent_prompt_15.md` and accepted `eligibility_status = "ROUND_FAIL"`. Oguz closed Stage 1b as FAIL. Round 2 and ML6 are cancelled. The holdout remains sealed and unscored. See the [Stage 1b closeout](docs/stage-1b-closeout.md) and local `docs/coding_task/agent_result_14.md`.
