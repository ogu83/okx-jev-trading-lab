# Task State

<!-- Claude maintains this file during the session.
     Update it after every significant step so the state survives compaction.
     The compaction_save.ps1 hook timestamps each compaction automatically. -->

## Current task (2026-12-05)
Oguz approved the [Stage 0 plan](tasks/plan.md). Tasks 1 through 3 are complete. The source discovery checkpoint is ready for review. The full historical acquisition and Stage 0 gate remain pending. [Task checklist](tasks/todo.md)

## Done
- [x] 2026-12-05: idea refined (vault `docs/ideas/okx-jev-futures-trading-lab.md`, copied here as IDEA.md); direction A chosen: CatBoost direction + Jev regime/news gate, NautilusTrader, $500-2K at <=3x only after demo passes
- [x] 2026-12-05: kickoff files: CLAUDE.md, IDEA.md, SPEC.md (stub), requirements.md (stub), tasks/plan.md (stub), tasks/todo.md, task_state.md, .hooks/, .claude/settings.json, .gitignore, git init on main
- [x] Split `book-recorder` from the historical data gate, recorded the Stage 1 requirements by module, and checked the published OKX source limits for the Stage 0 draft.
- [x] Incorporated documented outage limits, unsigned production acquisition, longest-common-window discovery and effective-dated instrument metadata. Updated the repository's credentialed-client rule.
- [x] On 2026-12-05 the public candle observation ran on Python 3.11. All three BTC-USDT-SWAP bars opening on 2026-12-04 at 11:00, 12:00 and 13:00 UTC returned different OHLCV tuples on flags 0 and 1.
- [x] Drafted the Stage 0 dependency order, acceptance checks and offline replay procedure.
- [x] Captured unsigned production instrument metadata for both swaps. Verified all six contract fields and both SHA-256 hashes in the local `data/okx/snapshots/task-1-review/manifest.json`. Six offline instrument tests passed on Python 3.11.

## Next step
Await checkpoint review before Task 4. Evidence is in the Stage 0 plan and local runs/stage-0/discovery-review.json.

## Blockers / open decisions
- OKX account region (EEA vs global) affects available perps and demo features
- News source for Stage 3 (CryptoPanic / RSS / X)
- 24/7 host for Stage 3+ (Mac Mini M4 vs VPS)

## Notes
- Gate before any Jev spend: Stage 1 must show profit factor > 1.2 out of sample over >= 12 months net of fees, funding and slippage.
