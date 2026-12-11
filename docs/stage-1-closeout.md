# Stage 1 closeout

**Stage 1 FAIL (development budget 3/3 exhausted).** The reviewer verified DM7.3 on 2026-12-11. All three rounds used development data. The holdout remains untouched and unscored.

| Round and change | Selected (H, tau) | BTC net PF / total net bp | ETH net PF / total net bp | Gate outcome |
| --- | --- | --- | --- | --- |
| 1 (DM5), v1 with 12 features at 1h, selected by mean hit rate | (1h, 0.50) | 0.835280 / -2,541.07* | 0.746802 / -11,329.94* | Procedure PASS, economics FAIL |
| 2 (DM6), v1 at 1h, 4h and 8h, selected by mean net PF | (8h, 0.55) | 0.972852 / -514.50 | 0.929664 / -2,356.78 | `DM6_ROUND_FAIL`, all three gates missed on both swaps |
| 3 (DM7), v2 with 23 features at the same three horizons | (8h, 0.55) | 0.927302 / -1,386.46 | 0.986673 / -483.23 | `DM7_ROUND_FAIL`, all three gates missed on both swaps |

\* DM5 reported negative mean net returns before funding and selected tau 0.50 by hit rate. The table uses the later DM6 evaluation of the identical frozen v1 1h predictions at tau 0.50 for the funded net PF and total net bp. Sources are the [DM5 review](../tasks/dm5-review.md), [DM6 result](coding_task/agent_result_4.md) and [DM7 result](coding_task/agent_result_8.md).

**Costs and baselines.** The funded evaluations used 5 bp taker fee and 2 bp adverse slippage per fill (14 bp round trip), 1x fixed unit notional per trade, and actual funding settlements in `(entry_utc, actual_exit_utc]`. The DM6 and DM7 gates required net PF strictly above 1.2, positive net PnL and higher net return per hourly mark-to-market drawdown than funded long buy-and-hold, and beating at least 951 of 1,000 seeded coin flips on each swap. Buy-and-hold net returns were +6,400.64 bp BTC and +1,794.90 bp ETH in both rounds. Selected-cell coin-flip counts (BTC / ETH) were 876 / 737 in DM6 and 771 / 862 in DM7, each out of 1,000 seeds (`202612070000` through `202612070999`). DM5 used a random directional hit-rate reference of about 33% BTC and 38% ETH.

**Pinned holdout prediction SHA-256** (primary and replay)

| Horizon | v1 (DM5/DM6) | v2 (DM7) |
| --- | --- | --- |
| 1h | `430c8473d59d48a4283021dc2d005f83ca09a51109685db39e81674ec64a3ec0` | `27f0725f1d2174ace29846f1b0fa17ce32da4b68f4ae1406df82bf172294b543` |
| 4h | `ac64206cf87c9a20204050832086a4732f60d652a508e964c8e33b1b045c344a` | `dae60637cda125e063b32fbd554f0a68e2ce8009bc7a4077b794961e665e2966` |
| 8h | `cb93ac02a7bc8ae13435a3371c3352e8114fbae7b601102eb1b447f5563cbe5b` | `af23b5b2f6dfce6d62f63a039478cd360a69bde5f3791cdf2f79c3e1731ca45c` |

**Frozen artifact paths** (braces list alternatives, and the empty alternative omits the suffix)

- Snapshot `data/okx/snapshots/stage-0-first`.
- V1 datasets `runs/stage-1/signal-dataset{,-replay,-1h-verify}` and `runs/stage-1/signal-dataset-{4h,8h}{,-replay}`.
- V1 models `runs/stage-1/direction-model{,-4h,-8h}{,-replay}` and `runs/stage-1/direction-model-development-review.json`.
- V2 datasets and models `runs/stage-1/{signal-dataset,direction-model}-v2-{1h,4h,8h}{,-replay}`.
- DM6 and DM7 reports `runs/stage-1/strategy-evaluation-{dev,dm7-dev}{,-replay}/development_evaluation.json`.
