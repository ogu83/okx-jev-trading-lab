# Meta-labeling, Stage 1b

**Approved by Oguz in chat on 2026-12-11, with the relative cut-off amendment.** Stage 1 remains `FAIL`. Stage 1b tests whether CatBoost can improve the net profit factor of a deterministic primary rule by accepting or skipping its trades. A single configuration must pass the four gates on both swaps in development and then on the one-time sealed holdout. This is an offline research slice for BTC-USDT-SWAP and ETH-USDT-SWAP. Jev and external feeds are excluded. [Direction B rationale](IDEA.md#recommended-direction) | [Stage 1 closeout](docs/stage-1-closeout.md)

## Data and point-in-time inputs

- Use only `data/okx/snapshots/stage-0-first`, pinned to manifest SHA-256 `e37e6bab28d27b56200998c5723dc885a917413dc7a759889bc85b2b0e438909`. Verify the manifest and input digests and reuse confirmed 1H bars, the outage mask and actual settled funding. Keeping the snapshot fixed isolates the strategy change and preserves the original phase wall.
- Reuse the exact ordered v2 feature allowlist and all time, mask and null rules in the [signal dataset contract](SPEC-signal-dataset.md#feature-schema-version-2-dm7-approved-by-oguz-2026-12-07). The only model inputs, in order, are:

  ```text
  return_1h, return_4h, return_24h, range_fraction_1h, realized_volatility_24h,
  volume_ratio_24h, range_ratio_24h, last_realized_funding_rate, other_swap_return_1h,
  other_swap_return_24h, hour_of_day_utc, day_of_week_utc, funding_rate_mean_3,
  funding_rate_mean_21, funding_rate_change_1, funding_rate_zscore_21, return_72h,
  return_168h, close_position_168h, realized_volatility_168h, volatility_ratio_24h_168h,
  other_swap_return_4h, return_spread_24h
  ```

  Meta-only model inputs are the empty list. Side and barrier metadata are execution keys outside the model matrix. The relevant return and volatility are already present, so adding them again would expand the feature set without adding information. Compute v2 features from phase-scoped snapshot inputs and the existing feature definitions. Stage 1 prediction files and labels play no part in Stage 1b.
- At UTC boundary `E`, the entry price is the close of `[E - 1h, E)`, which is known at `E`. The entry bar must be present and unmasked. The source features include only bars closed by `E` and v2's strictly earlier realized funding events. The next bar is inaccessible at the decision.

## Primary rules

The rule family comes from the sign-of-own-past-return construction in Moskowitz, Ooi and Pedersen, *Time Series Momentum* (2012), and the deterministic-side fallback in [IDEA.md](IDEA.md#recommended-direction). The one-day and one-week lookbacks are pre-registered adaptations to existing v2 inputs. The literature motivates the construction. These intraday settings were chosen without using any Stage 1 performance results.

| Rule ID | Logic at decision `E` | Reason |
| --- | --- | --- |
| `momentum_24h` | Long when `return_24h > 0`, short when `return_24h < 0`, otherwise abstain. | Tests the sign of the last full UTC-day-length window using an existing v2 return. |
| `momentum_168h` | Long when `return_168h > 0`, short when `return_168h < 0`, otherwise abstain. | Tests the same construction over a week to represent slower momentum without adding a feature. |

A null return abstains for that rule. Equal-to-zero returns abstain as well. Signs and inputs are independent for the two swaps.

## Triple-barrier labels and execution

Let `s = +1` for long or `-1` for short, `P0 = P(E)`, and `sigma` be the v2 `realized_volatility_24h` value at `E` (population standard deviation of the last 24 one-hour simple returns). Reuse that backward-only volatility estimator to avoid a second volatility feature or a fitted scale. Use the exact rational value represented by its stored float64 and exact snapshot decimal prices for barrier arithmetic and comparisons. Require finite `0 < sigma < 0.5` and positive `P0`. Otherwise the opportunity is unavailable, which excludes zero-width barriers and nonpositive barrier prices.

For a configuration with multiples `k_tp` and `k_sl`, set `TP = P0 * (1 + s * k_tp * sigma)` and `SL = P0 * (1 - s * k_sl * sigma)` once at entry. The scheduled time limit is `D = E + max_hold`. The multiples are fixed in units of hourly volatility, without rescaling by the deadline.

| Barrier ID | TP multiple | SL multiple | Maximum scheduled hold | Reason |
| --- | ---: | ---: | ---: | --- |
| `symmetric_8h` | 2 | 2 | 8h | Symmetric distances isolate the meta-filter from deliberately asymmetric payoffs. An eight-hour deadline spans one nominal funding interval. |
| `symmetric_24h` | 2 | 2 | 24h | Extends the deadline to one day at the same barrier distances, isolating time to resolution. |

For each eligible primary opportunity, scan forward one 1H bar at a time from `[E, E + 1h)`. Use the following resolver for both labels and executed trades.

1. On an available bar ending at `T <= D`, a long touches SL at `low <= SL` and TP at `high >= TP`. A short touches SL at `high >= SL` and TP at `low <= TP`. Equality counts. Check SL first on a bar touching both, because bar data lacks the price path. A stop fills at the worse of SL and the bar open (lower for long, higher for short), allowing an adverse gap. A TP fills at the target, with no favorable gap credit. Attribute every touched-bar exit to its bar close timestamp `T`. That timestamp is when the observation is available and fixes funding attribution without inventing an intrabar time.
2. On the available deadline bar, apply the barrier checks before the time exit. With no touch, exit at its close. During a documented masked hour, skip checks, fills and MTM marks and keep the position open. If the deadline is masked, exit at the close of the first subsequent available bar, with exit reason `time_limit_halt_extended`. Do not run barrier checks after the deadline. A missing unmasked bar is a validation failure. These choices preserve Stage 1's halt-extension and first-valid-close convention.
3. Require `D <= phase_end_utc` before scanning. The boundary candle may close exactly at the wall. The scan must never cross it, including on a halt extension. If a required exit cannot be resolved by the wall, fail the evaluation. Positions can cross an internal monthly fold boundary and are attributed to the entry fold. The scheduled-limit guard uses only calendar information and applies identically to the filtered and unfiltered strategies.
4. Set `label = 1` only for a TP exit. Set `label = 0` for SL, time limit or halt-extended time exit. Set `label_end_utc` to the actual exit timestamp, including any extension. Label all eligible primary opportunities independently of the subsequently simulated position book. This makes the target a per-opportunity counterfactual about TP and keeps the supervised rows independent of the chosen filter. Selection and performance use only executed, non-overlapping trades.

## Frozen binary model and decisions

Use CatBoost 1.2.8 with one fit per `(rule, barrier, instrument, fold)`, sorted by `decision_utc`. Train only on eligible opportunities with a resolved binary label. Use the frozen [Stage 1 expanded monthly folds and model settings](SPEC-direction-model.md) because reusing them isolates the label and side/filter change. Model parameters:

| Parameter | Value |
| --- | --- |
| `loss_function`, `eval_metric` | `Logloss`, `Logloss` for the binary target |
| `iterations`, `depth`, `learning_rate`, `l2_leaf_reg` | `300`, `4`, `0.03`, `10` |
| `boosting_type`, `bootstrap_type`, `random_strength` | `Plain`, `No`, `0` |
| `random_seed`, `thread_count`, `task_type` | `20261206`, `1`, `CPU` |
| `nan_mode` | `Min` |
| `use_best_model`, `allow_writing_files`, `verbose` | `False`, `False`, `False` |

Binary class IDs are `0` and `1`. Resolve the probability column by the fitted `classes_` mapping. Leave the multiclass-only `classes_count` unset. Pin CatBoost 1.2.8 defaults for unspecified settings. Use uniform weight per row, with no class weighting, calibration, early stopping, feature pruning or hyperparameter search. Abort and record a failed fit if either class is absent from a required training fold. A failed configuration prevents publishing a partial grid as a successful round.

- The first training pool starts at `2022-03-01T00:00:00Z`. Expanding training for each monthly fold starting at `S` requires `decision_utc < S` and actual `label_end_utc < S - 24h`. Equality at the purge boundary is excluded. Actual label end handles early exits and halt extensions while retaining the Stage 1 embargo.
- Development decisions are in `[2024-03-01T00:00:00Z, 2025-09-01T00:00:00Z)` (18 monthly folds). Fit once at each fold start. At validation, predict available primary opportunities using features and entry eligibility alone, with no label, exit, funding after entry, or future-bar information in the decision.
- For each fit `(rule, barrier, instrument, fold)`, let `b = n_tp / n_train` be an exact rational, with `n_tp` the number of label-1 rows and `n_train` the number of training rows after the purge. The fold cut-off is `p*_fold = b + delta`, with `delta in {0.00, 0.05, 0.10}` as exact decimals. Take the primary trade if and only if `Fraction(prob_float) >= Fraction(b) + Fraction(delta)`, inclusive. If `p*_fold > 1`, that fold takes no trades. Record `n_tp`, `n_train` and `b` for every fit in the development manifest. The cut-off asks whether the model is more confident than the fold's own training base rate, which is the meta-labeling question. It uses only training labels available at the fold start.
- Round 1 runs all **12 cells = 2 rules x 2 barriers x 3 deltas**. Fit the four rule/barrier pairs independently. No additional choices or opt-in exploratory readouts are part of Round 1.

## Evaluation, baselines and verdict

Run the existing [Stage 1 PnL and MTM conventions](SPEC-strategy-evaluation.md#pnl-engine-and-execution-conventions-dm6-approved-by-oguz-2026-12-07) with the specified variable exits. Each swap has one position book per strategy and cell. Ignore new signals while in a position and allow a fresh entry at the same hour as the previous exit. Charge 5 bp taker fee and 2 bp adverse slippage per fill on 1x fixed unit notional (14 bp round trip). Apply every actual funding settlement in `(entry_utc, actual_exit_utc]` with the Stage 1 side convention. Use exact arithmetic for net PnL, net PF and gate comparisons. Use Stage 1 hourly MTM marks and Risk = maximum drawdown in cumulative net bp. This preserves execution comparability while substituting barrier prices and timestamps for fixed-horizon exits.

- **Funded long buy-and-hold.** Use the Stage 1 long entry at phase start and exit at phase end per swap, with the same funding, costs and MTM conventions. Provides the same passive comparator.
- **Coin flip.** Retain Stage 1 seeds `202612070000..202612070999`, independent deterministic `(seed, inst_id)` streams and exact strict net PF comparisons. For each seed, randomize directions on the filtered strategy's executed entries, holding each actual exit timestamp, entry/exit price pair and settlement schedule fixed. Recompute signed price PnL and signed funding at the same costs. This is the Stage 1 conditional direction benchmark on the realized intervals and prices. A random side does not rescan the barriers.
- **Primary alone.** Independently simulate every eligible primary signal for the same rule/barrier pair on its own non-overlapping book, bypassing the probability gate. Apply the same fills, deadline, phase wall, funding, costs and MTM accounting. Report this comparator once per pair and swap. A separate book measures the cost and benefit of filtering, including opportunities freed by skipping earlier trades.
- **Qualification and selection.** Qualify a cell only with at least 200 closed, non-overlapping filtered trades and defined net PF on each swap. Rank by highest exact unweighted mean swap net PF, treating a positive-infinite mean as higher than any finite mean. Break exact ties by higher `delta`, then shorter `max_hold`, then shorter primary lookback. Equal performance prefers the stricter margin above base rate. The remaining tie-breaks prefer less scheduled exposure and the simpler lookback. PF is sum of positive net bp divided by absolute sum of negative net bp (positive with zero losses is infinity, losses with zero gains is zero, and no gains or losses is undefined).

Apply all four gates to the single selected cell and each swap:

| Gate | Exact requirement | Reason |
| --- | --- | --- |
| Net profit factor | Strictly `net_pf > 1.2`. | Keeps the Stage 1 economic threshold. |
| Funded buy-and-hold | Net bp strictly positive and net bp / hourly MTM max drawdown strictly above funded buy-and-hold on the same swap. Positive net with zero drawdown is infinite. | Tests net return relative to downside on the same basis. |
| Coin flip | Filtered net PF strictly beats at least 951 of 1,000 seed PFs, with ties excluded and the Stage 1 defined/undefined PF comparison. | Keeps the Stage 1 chance benchmark and strict percentile gate. |
| Primary rule alone | Filtered net PF strictly above the same swap's unfiltered primary net PF; both must be defined. Infinity ties fail. | Tests the incremental contribution of the meta-model. |

If no cell qualifies, report `INCONCLUSIVE`. If the selected cell misses any gate, report `ROUND_FAIL`. If both swaps pass all four, report `ELIGIBLE`. Never fall back to another cell after a gate failure. On holdout use the single frozen cell from development, the same 200-trade minimum per swap, and all four gates with fresh comparators evaluated within the same holdout. This preserves the evidentiary floor on the final test.

## Budget, review gates and sealed holdout

- **Two development rounds maximum.** Round 1 is the full registered grid on the fixed development window, one primary and one byte-identical offline replay of the same protocol. Do not retry after a performance readout or tune from partial results. Record failures and stop for review. A failed or inconclusive round ends Stage 1b unless a second round is authorized. An eligible round stops development and awaits the holdout decision.
- Round 2 is optional and starts only after a written diagnosis and Oguz's explicit approval in chat. It requires a reviewed, committed amendment fixing its exact protocol before any Round 2 work. The total envelope across Stage 1b is at most two primary rules, three barrier configurations and three delta values. Dates, cost semantics, embargo, benchmarks, gates and holdout stay fixed. An exhausted round budget without eligibility closes Stage 1b with the holdout unscored. No Round 2 experiment is authorized by this draft.
- **Data reuse.** The development window has already been evaluated in three Stage 1 rounds. A Stage 1b development pass is weaker evidence than performance on a fresh window, even with a new target, deterministic primary rule and pre-registered grid. The sealed holdout is the actual out-of-sample test and must remain sealed until the one authorized evaluation.
- **Holdout authority.** Score `[2025-09-01T00:00:00Z, 2026-12-05T19:00:00Z)` once at the frozen rule, barrier and delta, only after an `ELIGIBLE` development review and explicit authorization from Oguz in chat. Use 16 calendar folds, with the last capped at the wall. As in Stage 1, later holdout folds can train on labels from earlier holdout months only when those label ends satisfy the same strict 24-hour cutoff. This is part of the single authorized scorer. No pre-claim fitting on holdout labels, reading of holdout rows or exports of holdout predictions.
- **One-time claim (DM6.6 mechanism).** Verify approvals, development verdict, selected-cell provenance, approved spec revision and all eligible pre-claim pins from development-only manifests. Validate the snapshot manifest digest without loading holdout series. Before opening any holdout series, labels, predictions or outcomes, atomically create a claim with `O_CREAT | O_EXCL` in `runs/stage-1/.holdout-claim-ledger/`, keyed only by the pinned Stage 0 snapshot manifest SHA-256. Record UTC time, code/spec revisions, both approval references, selected rule/barrier/delta and development result/model-input digests. Preserve the exclusive claim immediately, across failure, interruption and success. Any existing claim aborts, independent of output path, strategy or round. Record holdout output digests only after the claim, publish one immutable report, and close as `Stage 1b PASS` only if the frozen cell passes on both swaps, otherwise `Stage 1b FAIL`. A failed claimed attempt leaves a consumed claim and requires review without another score.

## Implementation contract and acceptance

After approval, use Python 3.11, CatBoost 1.2.8, PyArrow and pytest. Put Stage 1b-specific logic in `src/okx_lab/meta_labeling/` and synthetic fixtures in `tests/meta_labeling/`. Reuse existing pure feature, split, PnL and benchmark logic where its contract matches. Keep UTC boundary names explicit, for example `label_end_utc < fold_start_utc - timedelta(hours=24)`. Future command interface:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/meta_labeling
.\.venv\Scripts\python.exe -m okx_lab.meta_labeling preflight --round 1 --snapshot data/okx/snapshots/stage-0-first
.\.venv\Scripts\python.exe -m okx_lab.meta_labeling evaluate-development --round 1 --snapshot data/okx/snapshots/stage-0-first --output runs/stage-1b/round-1
.\.venv\Scripts\python.exe -m okx_lab.meta_labeling evaluate-development --round 1 --snapshot data/okx/snapshots/stage-0-first --output runs/stage-1b/round-1-replay
# Gated on an ELIGIBLE review and explicit Oguz authorization
.\.venv\Scripts\python.exe -m okx_lab.meta_labeling score-holdout --snapshot data/okx/snapshots/stage-0-first --approval runs/stage-1b/approved-selection.json --output runs/stage-1b/holdout
```

- Tests first in each slice. Use synthetic fixtures for opposite sides, equal touches, double touches, gaps, final-bar priority, masked deadlines, funding at each boundary, unavailable rows, non-overlap, fold membership and exact embargo equality. Prove that changing future bars can change labels but cannot affect features and the entry decision.
- Test class mapping, unchanged parameters and feature order, exact relative cut-off equality, `p*_fold > 1`, per-fit counts and rational `b`, the independent primary book, fixed-price coin flips, every gate and tie-break, undefined PF, failure states and both phase guards. Use temporary synthetic files for authorization, digest mismatch, simultaneous claims and an interrupted claim. Require fail-closed output on an invalid fixture or existing claim.
- A completed development report must pin code/spec commits, configuration and data hashes, feature order, fold and actual-label-end audits, all 12 cells, baselines, selected cell and verdict. Verify clean input provenance and byte-identical offline replay before accepting results. Keep Stage 1 inputs, specs and results frozen. Publish Stage 1b outputs separately.

**Always** use phase-scoped offline inputs and the frozen protocol. **Ask first** for protocol approval, any Round 2 amendment, and one-time holdout authority. **Excluded** from Stage 1b are exchange clients, Jev, any live or demo trading and Stage 2+ work.

**Approved implementation checkpoint:** ML1 and ML2 on synthetic fixtures only. Stop for review before ML3.
