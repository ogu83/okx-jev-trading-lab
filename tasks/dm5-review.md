# DM5 development review

**Date:** 2026-12-07. **Reviewer:** Claude Code (review session), decision by Oguz. **Verdict:** procedure PASS, economics FAIL. Development review is **not approved for holdout scoring**. tau 0.50 is recorded as the selection under the V1 rule only; it is not frozen for `score-holdout`.

## Verified independently

- SHA-256 of `development.parquet` (`5acb91df...76a2`) and `holdout.parquet` (`430c8473...ec0`) match between `runs/stage-1/direction-model/` and `runs/stage-1/direction-model-replay/`, and match the review file. Review file SHA-256 `8e0c1f19...0c23`.
- Holdout export columns exclude label, label_status and forward_return. `score-holdout` does not exist. The holdout period `[2025-09-01, 2026-12-05 20:00)` remains unscored.
- Selection followed the predeclared rule (spec commit `3f9f58a`): tau 0.50 is the highest exact mean hit rate with at least 200 trades per swap.

## Findings

1. **Directional skill is real.** Development label shares are BTC long 34.2% / short 32.3% / no_trade 33.5% and ETH long 39.0% / short 36.9% / no_trade 24.1%. A random directional call hits about 33% (BTC) and 38% (ETH). At tau 0.50 the model hits 49.7% and 50.9%. Log loss beats the smoothed baseline by 0.046 (BTC) and 0.030 (ETH).
2. **The edge is smaller than the cost.** Gross mean signed 1h return per counted trade at tau 0.50 is +8.3 bp (BTC) and +2.3 bp (ETH) against a 14 bp round trip. Net is negative at every qualifying tau (BTC -12.5 / -9.6 / -5.7 bp, ETH -12.8 / -11.0 / -11.7 bp at 0.40 / 0.45 / 0.50), before funding. Net profit factor is therefore almost certainly below 1, far from the 1.2 gate.
3. **The V1 selection rule cannot see this.** Hit rate ignores the size of wins and losses and the cost, so it selected a losing threshold. Selection must use net economics.
4. **Gross edge grows with confidence** (BTC +1.5, +4.4, +8.3, +11.3 bp from tau 0.40 to 0.55) but the trade count collapses before it clears cost. At a one-hour horizon there is no qualifying point that pays.

## Decision (path A)

Do not score the holdout for V1. Keep every DM5 artifact unchanged and tag the commit `dm5-v1`. Revise in a DM6 round on development data only:

- Longer label horizons (4h and 8h, with 1h retained as the reference), with the same 14 bp taker cost band, features and CatBoost configuration.
- Build the strategy-evaluation PnL engine (fees, slippage, realized funding, halt handling, non-overlapping positions) and select by **development net profit factor**, not hit rate.
- Maker execution stays out of the primary result: Stage 1 has no historical order book, so fills cannot be validated. It may appear only as a labeled sensitivity.
- Development round budget: DM5 was round 1; at most 3 rounds in total before the holdout is either scored once or the Stage 1 gate is recorded as FAIL.
