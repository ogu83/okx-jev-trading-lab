# Direction model, Stage 1 V1

**Approved with amendments.** Train a three-class CatBoost classifier for each swap and produce auditable walk-forward probabilities and decisions for strategy evaluation. This module starts from the approved one-hour signal dataset. Its metrics describe classification performance. The strategy evaluation module measures the trading gate. [Capability map](SPEC.md) · [Signal dataset contract](SPEC-signal-dataset.md)

## Source and prediction runs

- Use only `runs/stage-1/signal-dataset/manifest.json` and its `dataset.parquet`. Verify the approved manifest SHA-256 `66b6db4b4b30a0f369bd009b858cf6d2cdd86c09db421d0411db1c9238802f86` and the Parquet SHA-256 `42593c9460587f3d8e5e4ed4abd12e5316589d796d0b6f6ebf63c99458bfeb69` before decoding rows. Require `stage-0-first`, schema version 1, the approved feature allowlist, one-hour horizon and frozen ±14 bp label rule. Copy upstream provenance digests from the verified manifest into the prediction run manifest.
- Freeze configuration, code revision, environment, feature order and split policy before training. Run development folds first, followed by holdout folds. Keep holdout rows out of development fitting and diagnostics. The expanding holdout protocol intentionally trains later holdout months on eligible labels from earlier holdout months without scoring them. The purge and gap prohibit using future labels or outcomes from the current evaluation fold.
- The `run` command is repeatable under the frozen protocol. Failed or interrupted runs can be rerun. Publish predictions and their manifest only when complete, keep completed runs intact, and record failed attempts separately. Every run scores development only. The separate holdout Parquet contains only instrument and fold keys, timestamps, probabilities and provisional decisions with abstention reasons. Development may carry label fields. The run never scores holdout predictions or emits holdout metrics.

## UTC splits

Split on `decision_utc` using half-open calendar periods. The available final December fold ends at the dataset boundary.

| Period | Decision time range |
|---|---|
| First training pool | `[2022-03-01 00:00, 2024-03-01 00:00)` |
| Development walk-forward | `[2024-03-01 00:00, 2025-09-01 00:00)`, 18 monthly folds |
| Locked holdout | `[2025-09-01 00:00, 2027-01-01 00:00)` intersected with the saved rows, 16 monthly folds including partial December 2026 |

At each month's start `S`, fit each swap separately on all eligible rows from the fixed training origin with `decision_utc < S` and `label_end_utc < S - 24h`. Use only rows with `label_status = valid` and a recognized class. Record the actual maximum training label end and number of rows removed by the purge and gap. The strict cutoff excludes labels ending exactly on the gap boundary. Predict the entire new decision month once with that month's model, including rows with unavailable labels. Preserve numeric feature nulls. Validate unique instrument/decision keys, UTC timestamps, and the source decision and label-end offsets.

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

Sort training rows by time within each swap. Use the pinned package defaults for unlisted settings and record the resolved fit parameters per fold. Use a fixed iteration count and no early stopping or out-of-sample hyperparameter search. There is one approved training configuration shared across all swap-month fits. Record the number of distinct training configurations actually attempted, the number of fits attempted and completed, and any failed attempts separately. [CatBoost training parameters](https://catboost.ai/en/docs/references/training-parameters/common)

Use **`tau = 0.45`** as the provisional default for exported decisions. Trade only when a unique argmax is `long` or `short`, its probability is at least `tau`, and the current candle is available as indicated by the non-null single-bar range feature. Otherwise export an abstention and its reason. Export model probabilities even on abstaining rows. At prediction time, decision logic uses probabilities and current candle availability. Development scoring joins label status after prediction. An informational sweep at `0.40, 0.45, 0.50, 0.55, 0.60` uses development predictions after the primary decisions are fixed. Record its threshold count separately from model configurations. The sweep has no authority to change thresholds, models or holdout reporting.

## Output and diagnostics

Write a versioned prediction Parquet and run manifest. Include every out-of-sample instrument/decision row exactly once, with phase, fold, source bar and decision timestamps, label end, three probabilities named by class, decision and abstention reason. Keep evaluation labels and validity separate from model inputs and decision logic. Record dataset and manifest hashes, the committed strategy-evaluation spec revision, code revision, package versions, feature order, class mapping, seed, configured and resolved parameters, fold bounds, counts and prediction file hash.

For each swap in development, report multiclass log loss on valid labels and the same-row class-frequency baseline. Each fold's baseline uses its eligible training class counts with add-one smoothing over the three classes. Use natural logarithms and a probability floor of `1e-15` for both log loss calculations. Aggregate by scoring rows. Report directional hit rate as correct calls divided by trades with valid labels. A traded row with actual `no_trade` is a miss. Report scored trades, trades lacking valid labels, coverage and abstentions alongside hit rate. A zero denominator yields null. Holdout outcomes and outcome-dependent counts are excluded from model-run diagnostics.

## Strategy evaluation handoff and one-time holdout scoring

- The future `SPEC-strategy-evaluation.md` will declare the final threshold selection rule, candidate grid, tie-break policy, and trade counting convention before inspecting any development result. Select the final tau from development data only. A candidate must reach **at least 200 development trades per swap**. If none qualifies, record **INCONCLUSIVE** and leave holdout scoring pending. The provisional default and informational sweep do not select the final tau.
- `score-holdout` is a separate command. It requires recorded approval of the strategy-evaluation spec and of the development review, plus a frozen selection record tied to the development results, the approved spec revision and the chosen prediction artifact. Validate the approval references, the qualifying trade counts, and all pinned digests before scoring. Apply the selected tau to the saved holdout probabilities using the same decision rule. Preserve the hashed prediction artifact and its provisional decisions.
- Atomically create an exclusive scoring claim in a stable local ledger keyed to the approved dataset hash before joining holdout outcomes to predictions. Changing the output path or rerunning the model does not grant another claim. Retain the claim and failure state after an interrupted or failed scoring attempt. Join labels by instrument and decision time from the hash-verified dataset after claiming access. Publish the scored results once at the selected tau. The scorer's full metric and gate contract belongs to the approved strategy-evaluation spec.

## Implementation contract and acceptance

Use Python 3.11, CatBoost 1.2.8, PyArrow and pytest. Proposed module and test paths are `src/okx_lab/direction_model/` and `tests/direction_model/`. Use typed UTC timestamps and explicit boundary names. For example, the eligibility expression is `label_end_utc < fold_start_utc - timedelta(hours=24)`.

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev,model]"
.\.venv\Scripts\python.exe -m pytest -q tests/direction_model
.\.venv\Scripts\python.exe -m okx_lab.direction_model preflight --dataset runs/stage-1/signal-dataset
.\.venv\Scripts\python.exe -m okx_lab.direction_model run --dataset runs/stage-1/signal-dataset --output runs/stage-1/direction-model
```

- Synthetic fixtures prove both phase boundaries, label-end purge including equality, monthly expanding fits, and partial final-month handling.
- Test manifest and Parquet integrity failures on synthetic files. Prove that interrupted model runs can be rerun and that the model run never scores or emits holdout metrics, even when holdout labels are available to the monthly training path.
- Test probability-to-class alignment, threshold equality, ties, masked rows, and valid-label-only scoring with known baseline and hit-rate results. Test that forward labels and metadata cannot enter training features or influence decisions.
- Synthetic runs with the same inputs and recorded environment reproduce probabilities and decisions. The real run exports and hashes both periods' predictions. Test the separate scoring boundary with fixtures covering missing approvals, ineligible thresholds, changed digests, concurrent claims and an existing incomplete claim.

**Always** preserve input files and the frozen split, cost, feature and training contracts. **Ask first** before changing any approved configuration or authorizing any separate holdout experiment. **Excluded** are live orders, strategy PnL and adaptive tuning.
