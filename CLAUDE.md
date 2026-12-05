# CLAUDE.md

Guidance for Claude Code in this repository.

## What this is
OKX perpetual futures trading lab: a CatBoost direction model with Jev (TypeSafe AI System One) as a regime and news gate, run on NautilusTrader. Built in staged gates: data -> CatBoost walk-forward backtest -> Nautilus backtest -> OKX demo A/B -> small live. The idea, evidence and gates are in [IDEA.md](IDEA.md); the spec is in [SPEC.md](SPEC.md).

## Session start
Run `pwsh .hooks/compaction_restore.ps1` (prints task_state.md) and continue from "Next step". Update task_state.md after every significant step.

## Workflow
1. SPEC.md via the spec-driven-development skill (from IDEA.md).
2. tasks/plan.md + tasks/todo.md via planning.
3. Build in thin slices (incremental-implementation), tests first for logic.
Start a stage only after the previous stage's gate passes and the result is recorded in task_state.md. Use the approved module spec for the current gate criteria.

## Hard safety rules (money)
- **No live trading code path until Stage 4 is explicitly approved by Oguz in chat.** Until then, run the demo-mode assertion on every OKX client constructed with credentials, before its first request (`flag="1"` in python-okx, `OKXEnvironment.DEMO` in NautilusTrader).
- Historical public market data uses unsigned production GETs with no exchange credentials (`flag="0"` in python-okx). Only the public candle comparison script requests the same sample with `flag="1"`. Its demo response stays outside the research store.
- Exchange and Jev keys live only in `.env` (gitignored). Never print, log, commit or paste them. Demo and live keys use different variable names (`OKX_DEMO_*` vs `OKX_LIVE_*`).
- Claude never places live orders, transfers funds or changes exchange account settings. Oguz does that.
- Risk firewall is deterministic code that the model and Jev cannot override: isolated margin only, max 3x leverage, 3% margin buffer (avoid OKX error 51008), max position size, daily loss limit, max drawdown kill switch, stale-data guard, max consecutive API errors.
- Jev never decides direction or writes rationales; it only returns typed gate decisions (Noul / Choice / Score).

## Validation rules (backtest honesty)
- Purged walk-forward CV with an embargo; never random K-fold on time series.
- All results net of taker/maker fees, funding payments and a slippage assumption; report the assumptions next to the number.
- Always compare against buy-and-hold and a coin-flip baseline with the same costs.
- No news through Jev in backtests (lookahead leakage); news gate is forward-only (demo).
- Log every Jev call (inputs, outputs, latency, cost) to the local store from the first call.

## Environment
- Windows 10, Python 3.11 via `py -3.11`; project venv at `.venv/` (hooks prefer `.venv/Scripts/python.exe`).
- Print ASCII only in scripts (cp1252 console).
- Docker: check `docker ps` before binding standard ports (other projects run on this machine).

## Hooks
- `.hooks/test_gate.ps1` (PostToolUse): runs pytest after any `git commit`; stops the loop on failures (skips while `tests/` does not exist; "no tests collected" is not a failure).
- `.hooks/compaction_save.ps1` (PreCompact): timestamps task_state.md.

## Git
- Default branch `main`. Private repo until results are worth publishing.
- No em dashes in docs; use semicolons or commas.
