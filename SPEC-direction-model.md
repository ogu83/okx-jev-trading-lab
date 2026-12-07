# Direction model, Stage 1 V1

**Approved with amendments (V1); DM6 approved by Oguz (2026-12-07).** Train a three-class CatBoost classifier for each swap and produce auditable walk-forward probabilities and decisions for strategy evaluation. This module starts from an approved signal dataset. Its metrics describe classification performance. The strategy evaluation module measures the trading gate. [Capability map](SPEC.md) · [Signal dataset contract](SPEC-signal-dataset.md) · [Strategy evaluation contract](SPEC-strategy-evaluation.md)

## Source and prediction runs

- In V1 (`dm5-v1`), use `runs/stage-1/signal-dataset/manifest.json` (SHA-256 `66b6db4b4b30a0f369bd009b858cf6d2cdd86c09db421d0411db1c9238802f86`) and `dataset.parquet` (SHA-256 `42593c9460587f3d8e5e4ed4abd12e5316589d796d0b6f6ebf63c99458bfeb69`). **DM6 approved by Oguz (2026-12-07):** keep `runs/stage-1/signal-dataset/` and `runs/stage-1/direction-model/` frozen and intact under tag `dm5-v1`, and accept any of the **three** approved horizon datasets for `H in {1h, 4h, 8h}` (`horizon_hours in {1, 4, 8}`), verifying each dataset's pinned manifest SHA-256 and Parquet SHA-256 (`1h`: `66b6db4b4b30a0f369bd009b858cf6d2cdd86c09db421d0411db1c9238802f86` / `42593c9460587f3d8e5e4ed4abd12e5316589d796d0b6f6ebf63c99458bfeb69`; `4h`: `5e1fa834e41dd90889be376ef5d92f6233c1f688bb09265d7851dfce6808787c` / `133392aa7a6bd20dbdcbb8bec91f63cdb35ddeec375a02bd95757e84f05fa658`; `8h`: `c016288e9d6ed38779f566b0bb23260ec489f9f2ac708f74ce71997dd1ef9219` / `4175068d36ba4763f31071b392b4c48142ca55b50f68fd5d614e4a72d302a448`) before decoding rows. Require `stage-0-first`, schema version 1, the approved 12-feature allowlist, `horizon_hours in {1, 4, 8}`, `label_end_utc == decision_utc + H`, and the frozen `+-14 bp` label rule. Copy upstream provenance digests and `horizon_hours` from the verified manifest into the prediction run manifest.
- Freeze configuration, code revision, environment, feature order and split policy before training. Run development folds first, followed by holdout folds. Keep holdout rows out of development fitting and diagnostics. The expanding holdout protocol intentionally trains later holdout months on eligible labels from earlier holdout months without scoring them. The purge and gap prohibit using future labels or outcomes from the current evaluation fold.
- The `run` command is repeatable under the frozen protocol. Failed or interrupted runs can be rerun. Publish predictions and their manifest only when complete, keep completed runs intact, and record failed attempts separately. Every run scores development only. The separate holdout Parquet contains only instrument and fold keys, timestamps, probabilities and provisional decisions with abstention reasons. Development may carry label fields. The run never scores holdout predictions or emits holdout metrics.

## UTC splits

Split on `decision_utc` using half-open calendar periods. The available final December fold ends at the dataset boundary.

| Period | Decision time range |
|---|---|
| First training pool | `[2022-03-01 00:00, 2024-03-01 00:00)` |
| Development walk-forward | `[2024-03-01 00:00, 2025-09-01 00:00)`, 18 monthly folds |
| Locked holdout | `[2025-09-01 00:00, 2027-01-01 00:00)` intersected with the saved rows, 16 monthly folds including partial December 2026 |

At each month's start `S`, fit each swap separately on all eligible rows from the fixed training origin with `decision_utc < S` and `label_end_utc < S - 24h`. Use only rows with `label_status = valid` and a recognized class. Record the actual maximum training label end and number of rows removed by the purge and gap. The strict cutoff excludes labels ending exactly on the gap boundary. **DM6 approved by Oguz (2026-12-07):** the existing strict cutoff `label_end_utc < S - 24h` remains valid and unchanged for all `H in {1h, 4h, 8h}` (`H <= 8h`): because `label_end_utc = decision_utc + H`, the latest eligible hourly training row has `label_end_utc <= S - 25h` and `decision_utc <= S - 25h - H` (purging `24 + H` unmasked hours, namely `25`, `28` and `32` rows per fold for `1h`, `4h` and `8h`), which guarantees both zero forward-label overlap with `[S, fold_end)` and a full 24-hour embargo prior to the maximum 24-hour feature lookback at `S`. Predict the entire new decision month once with that month's model, including rows with unavailable labels. Preserve numeric feature nulls. Validate unique instrument/decision keys, UTC timestamps, and the source decision and `H`-hour label-end offsets.

## Frozen model and trade rule

Use CatBoost 1.2.8 on CPU with numeric features only. Use exactly and in order the 12 fields in the dataset manifest. Set class IDs `0=short`, `1=no_trade`, `2=long` and explicitly map probability columns using the fitted classes.

| Parameter | Value |
|---|---|
| `loss_function`, `eval_metric` | `MultiClass`, `MultiClass` |
| `iterations`, `depth`, `learning_rate`, `l2_leaf_reg` | `300`, `4`, `0.03`, `10` |
| `boosting_type`, `bootstrap_type`, `random_strength` | `Plain`, `No`, `0` |
| `random_seed`, `thread_count`, `task_type` | `20261206`, `1`, `CPU` |
| `nan_mode`, `classes_count` | `Min`, `3` |
| `use_best_model`, `allow_writing_files`, `verbose` | `False`, `False`, `False` |

Sort training rows by time within each swap. Use the pinned package defaults for unlisted settings and record the resolved fit parameters per fold. Use a fixed iteration count and no early stopping or out-of-sample hyperparameter search. In V1 (`dm5-v1`), one approved training configuration was shared across all 68 swap-month fits. **DM6 approved by Oguz (2026-12-07):** keep the exact same CatBoost configuration, feature order, folds, split dates, seed (`20261206`), provisional `tau = 0.45`, and informational `tau` grid (`0.40, 0.45, 0.50, 0.55, 0.60`); the label horizon `H in {1h, 4h, 8h}` is the only change. Record **3 horizon configurations** across the DM6 round (1 per horizon run, **68 fits each**, 204 fits total across the three horizon exports), plus fits attempted, completed and failed per run, while keeping holdout exports strictly label-free (`label`, `label_status` and `forward_return` excluded; zero holdout metrics emitted) exactly as in DM4 and DM5. [CatBoost training parameters](https://catboost.ai/en/docs/references/training-parameters/common)

Use **`tau = 0.45`** as the provisional default for exported decisions. Trade only when a unique argmax is `long` or `short`, its probability is at least `tau`, and the current candle is available as indicated by the non-null single-bar range feature. Otherwise export an abstention and its reason. Export model probabilities even on abstaining rows. At prediction time, decision logic uses probabilities and current candle availability. Development scoring joins label status after prediction. An informational sweep at `0.40, 0.45, 0.50, 0.55, 0.60` uses development predictions after the primary decisions are fixed. Record its threshold count separately from model configurations. The sweep has no authority to change thresholds, models or holdout reporting.

## Output and diagnostics

Write a versioned prediction Parquet and run manifest. Include every out-of-sample instrument/decision row exactly once, with phase, fold, source bar and decision timestamps, label end, three probabilities named by class, decision and abstention reason. Keep evaluation labels and validity separate from model inputs and decision logic. Record dataset and manifest hashes, the committed strategy-evaluation spec revision, code revision, package versions, feature order, class mapping, seed, configured and resolved parameters, fold bounds, counts and prediction file hash.

For each swap in development, report multiclass log loss on valid labels and the same-row class-frequency baseline. Each fold's baseline uses its eligible training class counts with add-one smoothing over the three classes. Use natural logarithms and a probability floor of `1e-15` for both log loss calculations. Aggregate by scoring rows. Report directional hit rate as correct calls divided by trades with valid labels. A traded row with actual `no_trade` is a miss. Report scored trades, trades lacking valid labels, coverage and abstentions alongside hit rate. A zero denominator yields null. Holdout outcomes and outcome-dependent counts are excluded from model-run diagnostics. *Clarification (2026-12-07, DM6.2):* for multi-horizon consistency with `strategy-evaluation`'s `horizon_exceeds_phase_end` guard, exclude development rows with `label_end_utc > 2025-09-01 00:00 UTC` (the last `H - 1` development decisions per swap: `0` for `1h`, `3` for `4h`, `7` for `8h`) from development diagnostics before computing log loss, baseline log loss, trades, abstentions, trade coverage or hit rate, and report `excluded_boundary_rows` per swap; this diagnostics-only exclusion leaves all gates, the DM6 selection rule, and the frozen `dm5-v1` `1h` artifacts unchanged.

## Strategy evaluation handoff and one-time holdout scoring

- **DM6 approved by Oguz (2026-12-07):** `SPEC-strategy-evaluation.md` fixes the DM6 candidate grid (`H in {1h, 4h, 8h}` by `tau in {0.40, 0.45, 0.50, 0.55, 0.60}`, **15 candidates**), non-overlapping `H`-hour trade counting convention, **200 non-overlapping development trades per swap** qualification floor, selection by unweighted mean swap development net profit factor, tie-break policy, development holdout-eligibility checks (`net PF > 1.2` per swap, beats funded buy-and-hold on net return per unit of maximum drawdown on each swap, exceeds the 95th percentile of the 1,000-seed coin-flip net PF distribution per swap), and the **3-round development budget** (DM5 used round 1 of 3; DM6 is round 2 of 3). Select the final `(H, tau)` from development data only. If no candidate reaches 200 non-overlapping trades per swap, record **INCONCLUSIVE**; if the selected candidate fails development holdout eligibility, record **DM6 round FAIL** and leave holdout unscored. The provisional `0.45` export and informational classification sweep do not select `(H, tau)`.
- `score-holdout` is a separate command belonging to `strategy-evaluation` (**DM6 approved by Oguz (2026-12-07)**). It requires recorded approval of `SPEC-strategy-evaluation.md` and of an eligible development review (`ELIGIBLE`), plus a frozen selection record tied to the development results, the approved spec revision, the selected horizon dataset digest and the chosen `holdout.parquet` prediction artifact. Validate the approval references, the qualifying non-overlapping trade counts, the development eligibility verdict, and all pinned digests before scoring. Apply the selected `(H, tau)` to the saved holdout probabilities using the identical non-overlapping PnL engine and cost model. Preserve all hashed prediction artifacts and their provisional decisions.
- **DM6 approved by Oguz (2026-12-07):** atomically create an exclusive Stage-1-wide scoring claim in a stable local ledger keyed to the approved **Stage 0 snapshot manifest hash** (`stage-0-first`, `e37e6bab28d27b56200998c5723dc885a917413dc7a759889bc85b2b0e438909`), recording the selected `(H, tau)`, selected horizon dataset hash, and selected `holdout.parquet` hash before reading or joining holdout outcomes or holdout-period prices/funding. Keying the ledger to `stage-0-first` rather than a single horizon's `dataset_file_sha256` ensures that having three horizon datasets (`1h`, `4h`, `8h`) still permits at most **one** holdout scoring claim across Stage 1. Changing the output path, switching horizons, or rerunning a model does not grant another claim. Retain the claim and failure state after an interrupted or failed scoring attempt. Join holdout inputs only after claiming access, and publish the scored holdout results once at the selected `(H, tau)`. The scorer's full metric, benchmark and gate contract lives in `SPEC-strategy-evaluation.md`.

## Implementation contract and acceptance

Use Python 3.11, CatBoost 1.2.8, PyArrow and pytest. Proposed module and test paths are `src/okx_lab/direction_model/` and `tests/direction_model/`. Use typed UTC timestamps and explicit boundary names. For example, the eligibility expression is `label_end_utc < fold_start_utc - timedelta(hours=24)`.

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev,model]"
.\.venv\Scripts\python.exe -m pytest -q tests/direction_model
.\.venv\Scripts\python.exe -m okx_lab.direction_model preflight --dataset runs/stage-1/signal-dataset
.\.venv\Scripts\python.exe -m okx_lab.direction_model run --dataset runs/stage-1/signal-dataset --output runs/stage-1/direction-model
# DM6 approved by Oguz (2026-12-07): 4h and 8h horizon runs (keeping dm5-v1 1h output intact)
.\.venv\Scripts\python.exe -m okx_lab.direction_model preflight --dataset runs/stage-1/signal-dataset-4h
.\.venv\Scripts\python.exe -m okx_lab.direction_model run --dataset runs/stage-1/signal-dataset-4h --output runs/stage-1/direction-model-4h
.\.venv\Scripts\python.exe -m okx_lab.direction_model preflight --dataset runs/stage-1/signal-dataset-8h
.\.venv\Scripts\python.exe -m okx_lab.direction_model run --dataset runs/stage-1/signal-dataset-8h --output runs/stage-1/direction-model-8h
```

- Synthetic fixtures prove both phase boundaries, label-end purge including equality, monthly expanding fits, and partial final-month handling.
- Test manifest and Parquet integrity failures on synthetic files. Prove that interrupted model runs can be rerun and that the model run never scores or emits holdout metrics, even when holdout labels are available to the monthly training path.
- Test probability-to-class alignment, threshold equality, ties, masked rows, and valid-label-only scoring with known baseline and hit-rate results. Test that forward labels and metadata cannot enter training features or influence decisions.
- Synthetic runs with the same inputs and recorded environment reproduce probabilities and decisions. The real run exports and hashes both periods' predictions. Test the separate scoring boundary with fixtures covering missing approvals, ineligible thresholds, changed digests, concurrent claims and an existing incomplete claim.

**Always** preserve input files and the frozen split, cost, feature and training contracts. **Ask first** before changing any approved configuration or authorizing any separate holdout experiment. **Excluded** are live orders, strategy PnL and adaptive tuning.
