# Stage 1c funding carry specification

**Status: Stage 1c approved by Oguz (2026-12-13).** This is the final hypothesis. The default OKX fee tier is approved: spot 10 bp taker and perpetual 5 bp taker, with 2 bp slippage per fill. The net annualized hurdle is 5% of capital. Holdout scoring is at most once and requires every development gate plus approval in chat.

## Instruments and data

Use equal-notional, 1x positions, one unit notional per pair: `BTC-USDT` with `BTC-USDT-SWAP`, and `ETH-USDT` with `ETH-USDT-SWAP`. Development is `[2022-03-01T00:00:00Z, 2025-09-01T00:00:00Z)`. The holdout is `[2025-09-01T00:00:00Z, end of snapshot)` and remains unused until approved.

Extend Stage 0 with hourly production spot candles for both spot instruments in `data/okx/snapshots/stage-0-spot`, from public unsigned GETs (`flag=0`, no credentials), over the exact `stage-0-first` window. Apply all verification, outage-mask, manifest, checksum, and atomic-publication rules in `SPEC-market-data.md`; existing snapshots and every `runs/` tree remain frozen. Never read holdout rows for analysis.

## PnL, costs, resets, and risk

Fixed quantities at entry are `q_s = 1 / S_e` and `q_p = 1 / P_e`. Spot PnL is `S_x / S_e - 1`. Perpetual short PnL is `1 - P_x / P_e`. For each settlement `t` in `(e, x]`, funding is `+rate_t * P_t / P_e`, where `P_t` is the perpetual close of the last fully closed hour at or before `t`.

Costs are charged on each fill's notional: entry cost is `0.0012 + 0.0007` and exit cost is `0.0012 * S_x / S_e + 0.0007 * P_x / P_e`. Report funding income, basis PnL (the two leg returns combined), and costs separately.

When an hourly perpetual close reaches `1.5 x` the current leg entry price, close both legs and reopen both at unit notional at that close. A reset costs exit plus entry costs; PnL is banked using simple interest with no compounding. At 1x, liquidate if any hourly perpetual high reaches `P_entry * (2 - mmr)` using the current leg entry. The frozen BTC-USDT-SWAP and ETH-USDT-SWAP instrument responses contain no maintenance-margin tier or `mmr` field, so pin conservative `mmr = 1%` for both swaps, sourced to this fallback assumption. The 3x sensitivity uses capital `1 + 1/3`, reset trigger `1.2 x`, and liquidation level `P_entry * (1 + 1/3 - mmr)`.

Funding settles at hour `T`; evaluate at the first hourly close strictly after `T`, using settlements with `settlement_time < decision_utc`. Fills occur at that decision close. Thresholds are `theta_in = {0.0001, 0.0002, 0.0003}` and `theta_out = 0`. An exit requires at least 72h after entry. Force-close at the last development close with exit costs.

If either leg is masked or missing at a fill hour, move the fill to the first hour where both are unmasked. MTM carries the last valid closes through masked hours. Funding still accrues at actual settlement times.

Capital is `2.0` at 1x and `1 + 1/3` in the 3x sensitivity. Net annualized return is `(sum of net PnL / capital) * 8760 / development_hours`, where development hours cover the whole phase including flat time. Drawdown is maximum drawdown on cumulative hourly MTM PnL divided by capital.

## Rules and selection

`R0` opens one trip at the first development hour and is always on until phase end; its random-timing gate is replaced by the hurdle gate. `R1` uses the trailing mean of the last `k` realized settlements with `settlement_time < decision_utc`, opens above `theta_in`, closes at or below zero, and holds at least 72h. The only grid is `k = 21` and the three thresholds above. Select the highest unweighted mean net annualized return on capital across both pairs; ties go to higher `theta_in`.

## Gates and random timing

Each pair must exceed the 5% hurdle, have MTM maximum drawdown below 10% of capital, and have no liquidation. R1 must beat R0 on net return per unit of MTM maximum drawdown. If R1 fails that comparison but R0 passes the first two gates, R0 is the candidate. Buy-and-hold is context only.

The random baseline uses seeds `202612130000..202612130999`. For each pair it has the same number of round trips, excluding resets, and the same total market hours as the candidate. Entries are random decision hours; holding time is split randomly across non-overlapping trips that fit the phase. It uses identical costs, resets, and funding. The candidate must strictly beat at least `951 / 1000` seeds on each pair. R0 uses the hurdle replacement above.

Report per pair and rule cell: funding income, basis PnL, costs, reset count, trip count, time in market, net annualized return, and maximum drawdown, plus buy-and-hold context.

There is one development round. Failure is `Stage 1c FAIL`, terminal, and never opens the holdout. Stage 1 exposed development funding statistics including the frequent `+1 bp` floor. R0 has no parameters; the R1 grid was chosen before spot data was fetched or carry PnL was computed.
