# Strategy evaluation, Stage 1 V1

**Draft for review.** This commit fixes the development threshold selection protocol before any real model result. Holdout scoring requires approval of the full strategy-evaluation spec and the development review. [Direction-model contract](SPEC-direction-model.md)

## Development threshold selection

Use the 18 development folds only. Evaluate the same common threshold for both swaps on the fixed grid `0.40, 0.45, 0.50, 0.55, 0.60`. Apply the unique-argmax decision rule, candle availability check and inclusive threshold exactly as specified by the direction model. Count one trade per distinct instrument and decision time where the rule gives a directional decision and a valid label is available. This is a scored one-hour signal count for threshold selection. A valid `no_trade` outcome on a directional decision counts as a trade and a miss. Report emitted signals lacking valid outcomes separately.

A candidate qualifies only if it has at least **200 counted development trades on each swap**. Among qualifying candidates, maximize the unweighted mean of the two swaps' directional hit rates. Compare the rates as exact ratios and choose the higher threshold on an exact tie. A common threshold avoids per-swap parameter selection. If no candidate qualifies, record **INCONCLUSIVE** and leave holdout scoring pending. Keep the provisional model export at `0.45`.

Persist the candidate results, selected threshold or inconclusive verdict, counting rule, development diagnostics digest, approved dataset hash, model prediction artifact hashes and the revision of this spec. Use the selected value for the primary holdout evaluation. There is no holdout threshold sweep.

## Holdout and review

The model run exports separate holdout predictions without outcome columns. Prior holdout labels can enter later monthly fits only through the expanding history and the strict purge. They do not produce holdout scores in the model run. After both approvals, the scorer verifies the run and dataset hashes, atomically claims scoring for the approved dataset, and joins outcomes from that dataset by instrument and decision time.

The full execution, funding, benchmark and pass/fail protocol will be specified for approval before the scorer runs. This draft predeclares threshold selection.
