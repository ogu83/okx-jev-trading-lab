# Stage 1b closeout

**2026-12-11. Stage 1b FAIL.** The registered development grid returned `eligibility_status = "ROUND_FAIL"`. Oguz closed Stage 1b after one of two possible development rounds. The holdout remains sealed and unscored.

## Development result

The experiment used 18 monthly folds from March 2024 through August 2025 and the approved relative probability cut-off. All 12 cells qualified by taking at least 200 non-overlapping trades and having a defined net profit factor (PF) on each swap. The selected cell was `momentum_24h / symmetric_24h / delta 0.10`. Its unweighted mean swap net PF of 0.839647 led the grid. The runner-up, `momentum_168h / symmetric_24h / delta 0.10`, scored 0.829119.

Costs were 5 bp taker fee and 2 bp adverse slippage per fill (14 bp round trip), plus realized funding in `(entry_utc, actual_exit_utc]`, at 1x fixed unit notional.

| Swap | Trades | Gross PF | Net PF | Net bp | Funding bp | Hourly MTM drawdown bp |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BTC-USDT-SWAP | 248 | 0.806978 | 0.602492 | -6,029.05 | +2.55 | 6,791.88 |
| ETH-USDT-SWAP | 221 | 1.283689 | 1.076802 | +1,303.85 | -9.58 | 3,126.40 |

| Gate | BTC-USDT-SWAP | ETH-USDT-SWAP |
| --- | --- | --- |
| Net PF strictly above 1.20 | Fail (0.602492) | Fail (1.076802) |
| Positive net bp and net/MTM drawdown above funded buy-and-hold | Fail (-6,029.05 bp, -0.887685 vs 1.148974) | Pass (+1,303.85 bp, 0.417046 vs 0.201959) |
| Strictly beat at least 951 of 1,000 coin flips by net PF | Fail (69) | Fail (943) |
| Net PF strictly above the matched unfiltered primary | Fail (0.602492 vs 0.668562) | Pass (1.076802 vs 0.769001) |

Every cell fell below the 1.20 net PF gate on both swaps. Funded buy-and-hold matched Stage 1 exactly at +6,400.64 bp for BTC and +1,794.90 bp for ETH.

## Reproducibility

- Code `eaf03453d559eabf8566846ef5bd844dc72f911b`, approved spec `0140b7811deead26d43b92e2b54b71d61558e35a`, Stage 0 snapshot manifest SHA-256 `e37e6bab28d27b56200998c5723dc885a917413dc7a759889bc85b2b0e438909`.
- The `development_evaluation.json` files in `runs/stage-1b/round-1` and `runs/stage-1b/round-1-replay` matched byte for byte (377,876 bytes). Both have SHA-256 `1921cbd322053d5d1c49535c8c1f2814db47dbdebc697e5a5d73a00d39dee793`.
- All 31 protected trees matched before the run, after replay and at closeout. This covers the 30 top-level entries under `runs/stage-1` and the Stage 0 snapshot. Both development claims are preserved and the holdout claim ledger is absent.
- The default test suite passed with 227 tests and 4 skips. The local `docs/coding_task/agent_result_14.md` contains all 24 swap-cells, eight fit summaries, eight primary-only baselines, run timings and the complete hash table. Run artifacts and the local handoff are Git-ignored.

[Approved Stage 1b spec](../SPEC-meta-labeling.md) | [Stage 1 closeout](stage-1-closeout.md)
