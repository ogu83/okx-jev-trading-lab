# Lessons learned

Oguz stopped the project on 2026-12-11 after **Stage 1 FAIL (development budget 3/3 exhausted)**.

**What was tested.** The CatBoost direction model was evaluated on BTC-USDT-SWAP and ETH-USDT-SWAP in the development window from 2024-03-01 to 2025-09-01 UTC, exclusive of the end date. Round 1 used the 1h horizon. Rounds 2 and 3 evaluated 1h, 4h and 8h. The funded evaluations applied a 5 bp taker fee and 2 bp adverse slippage per fill, 1x fixed unit notional, and actual funding settlements.

**Result.** No development round cleared its gates. The highest-ranked qualifying cell in Round 3, 8h at tau 0.55, had gross profit factors of 1.149 for BTC and 1.158 for ETH (about 1.15). Both fell below the 1.2 net profit factor threshold even before costs. Both swaps also missed the funded buy-and-hold and coin-flip gates.

**Reusable methods.** The Stage 0 pipeline produced a frozen market-data snapshot with gap checks, an outage mask and actual settlement times for delayed funding. The offline evaluations replayed byte for byte. Purged walk-forward cross-validation kept training labels clear of evaluation folds. The predeclared three-round budget, one-shot evaluations and pinned hashes fixed the inputs and stopping rule. The holdout stayed sealed throughout.

**Observations after results.** Some cells below the 200-trade floor showed positive net PnL, and the maker-fee sensitivity showed positive net PnL at the selected Round 3 cell. These post-result observations provide no evidence that either approach would pass the gates. Passive maker fills were unvalidated.

**Holdout.** The holdout remains sealed and unscored. A future project could use it only for a hypothesis pre-registered without inspecting it. The pinned digests and frozen artifact paths are in the [Stage 1 closeout](stage-1-closeout.md).

## Stage 1b (meta-labeling)

The unfiltered momentum rules lost money, with net profit factors (PF) from 0.65 to 0.81. Gross PF was below 1 in 11 of 12 filtered BTC cells. The meta-filter improved net PF over the matched primary in 14 of 24 swap-cells. Every cell fell below 1.2 on both swaps. ETH had the best single-swap result at net PF 1.08 and +1,304 bp over 221 trades, and missed the coin-flip gate at 943 of 1,000. The relative cut-off accounted for training base rates ranging from 0.38 to 0.49. The holdout remains sealed and unscored across both stages and is available for one future pre-registered hypothesis.
