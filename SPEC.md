# OKX Jev Trading Lab V1 capability map

**Approved scope.** V1 tests whether a one-hour CatBoost signal on BTC-USDT-SWAP and ETH-USDT-SWAP beats buy-and-hold and a coin-flip benchmark after costs. This map incorporates the approved revisions to the original research proposal. [Original idea](IDEA.md)

| Module ID | Responsibility and reviewable output | Depends on |
|---|---|---|
| [`market-data`](SPEC-market-data.md) | Acquire the longest common production candle and realized-funding history for both swaps. The minimum is three calendar years. Publish per-series sources, REST limits and archive backfill, an evidenced outage mask, instrument specifications and changes, and optional OI eligibility. | None |
| `book-recorder` | Capture timestamped public L2 order-book snapshots going forward and report recording gaps. The recorder can run independently at any point. | None |
| `signal-dataset` | Build point-in-time hourly features and cost-aware next-hour labels. Features and labels whose inputs or horizons touch a masked outage are null and never filled (including pre-halt bars such as `2022-12-18T07:00:00Z` whose next-hour return enters a masked hour). Label valid returns inside or on the round-trip fee band as no trade. Include OI only when the Stage 0 report marks it eligible. Stage 1 excludes all order-book features. | `market-data` |
| `direction-model` | Train CatBoost with the cost-aware labels using purged walk-forward splits and an embargo. Export timestamped out-of-sample probabilities and trade decisions, including abstentions. | `signal-dataset` |
| `strategy-evaluation` | Compare the model with a funded long perpetual buy-and-hold and a multi-seed coin-flip distribution. Apply the same fee, funding and slippage conventions, and model the inability to exit open positions during a masked trading halt. Report net PnL, profit factor, maximum drawdown and trade count for the model and benchmarks. | `market-data`, `direction-model` |

**Build order.** The Stage 0 gate depends solely on `market-data`. After it passes, build `signal-dataset`, `direction-model` and `strategy-evaluation` in that order. None of those modules reads `book-recorder` output in V1.

**Stage 1 gate.** Over at least 12 months out of sample, the model must have net profit factor above 1.2 and beat both benchmarks after costs. The evaluation spec must fix the seed set and the distribution statistic used for pass/fail before inspecting results. Buy-and-hold pays positive funding and receives negative funding while the long is open. A failed gate stops progression to Stage 2.

**Deferred from V1.** Daily market cap and BTC dominance require a separate source with verifiable historical publication times. Both are excluded from the V1 dataset. NautilusTrader, Jev, news and account-connected trading belong to later stages.
