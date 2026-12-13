# Stage 1c funding carry specification

**Status: Stage 1c draft, pending approval (2026-12-13).** Documentation only. This does not authorize acquisition, computation, development evaluation, or holdout scoring.

## Purpose and data

Stage 1c tests delta-neutral funding carry: long spot and short perpetual. Use equal-notional, 1x positions, one unit notional per pair: `BTC-USDT` with `BTC-USDT-SWAP`, and `ETH-USDT` with `ETH-USDT-SWAP`.

Extend Stage 0 with hourly production spot candles for both spot instruments in `data/okx/snapshots/stage-0-spot`, from public unsigned endpoints, over the same window as `stage-0-first`. Apply all verification, outage-mask, manifest, source, checksum, and atomic-publication rules in `SPEC-market-data.md`; existing snapshots stay frozen. Never read candles or funding at or after `2025-09-01T00:00:00Z` outside an approved holdout run.

Development is `[2022-03-01T00:00:00Z, 2025-09-01T00:00:00Z)`. The holdout is `[2025-09-01T00:00:00Z, end of snapshot)`, unused by all stages, with one atomic claim and at most one score after development gates pass and Oguz approves.

## PnL, costs, capital, and risk

Per fill, assume spot costs 10 bp fee plus 2 bp slippage and perpetual costs 5 bp fee plus 2 bp slippage. Four fills per cycle cost 38 bp. The fee tier is an assumption requiring confirmation against Oguz's OKX account. A maker variant is labeled sensitivity only.

Both legs enter and exit at the same hourly close. For entry `e` and exit `x`, with spot closes `S` and perpetual closes `P`, unit-notional PnL is:

`gross_pnl = (S_x / S_e - 1) + (P_e / P_x - 1) + sum(rate for settlements with e < settlement_time <= x)`

`net_pnl = gross_pnl - 0.0038`

The short receives realized funding, so the funding sum is positive to the position. Report funding income, basis PnL, and costs separately. Basis movement is included automatically through the two leg returns.

Capital per pair is `2 x notional`: the spot leg plus 1x isolated margin on the short. Compute hourly MTM on the combined position and drawdown against this capital. At 1x, liquidate if any hourly perpetual high reaches approximately `entry_perpetual_price * (2 - maintenance_margin_rate)` or higher, using the exact OKX tier formula if already present in instrument specifications; otherwise use this conservative approximation. Report a labeled 3x-perpetual-margin sensitivity with capital `1.33 x notional` and its liquidation check.

## Rules and selection

Only two rules exist. `R0` always opens at the first development hour and closes at phase end; it has no parameters. `R1` checks at each settlement the trailing mean of the last `k` realized settlements with `settlement_time < decision_utc`. It opens above `theta_in`, closes at or below `theta_out`, and holds at least 72h before exit. The fixed grid is `k = 21`, `theta_in in {1.0, 2.0, 3.0}` bp per 8h, and `theta_out = 0`. No other parameters or post-result tuning are allowed.

Select the R1 cell with the highest unweighted mean net annualized return on capital across both pairs. Ties go to higher `theta_in`.

## Gates and anti-snooping

On each pair, the candidate must have net annualized return on capital above 5% (a USDT savings or T-bill hurdle assumption), hourly combined MTM maximum drawdown below 10% of capital, and no liquidation. R1 must beat R0 on net return per unit of MTM maximum drawdown. If R1 fails this comparison but R0 passes the first two gates, R0 is the candidate. The candidate must beat the 95th percentile of a 1,000-seed random-timing baseline with the same number of round trips and average holding time. Buy-and-hold is reported for context only, not as a gate.

There is one development round. Failure is `Stage 1c FAIL`, terminal, and never opens the holdout. Stage 1 work exposed development funding statistics, including the frequent `+1 bp` floor. R0 has no parameters. The R1 grid was chosen by the reviewer before spot data was fetched or carry PnL was computed.

The prior project record says Stage 1b was terminal and the project stopped; this draft follows the 2026-12-13 decision to reopen one final hypothesis. Oguz must approve that reopening, confirm the fee tier and 5% hurdle, approve the liquidation approximation if exact tiers are unavailable, and approve any one-time holdout claim.
