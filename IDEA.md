# OKX Futures Trading Lab: CatBoost Signal + Jev Regime Gate

## Problem Statement

How might we find a net-of-fees trading edge on OKX perpetual futures by pairing a classical ML direction model (CatBoost) with Jev as a fast regime and news gate, and prove it on a backtest and in OKX demo trading before any real money is at risk?

## Background: what already exists (checked 2026-12-05)

Source research: Gemini Notebook "Autonomous Trading with Jev AI and OKX" (23 sources, `https://notebook.google.com/notebook/2c030967-6106-4c8b-8fb9-4bd89924732f`), repo stats verified with `gh api`.

| Repo | Stars | Lang | License | Relevance |
| --- | --- | --- | --- | --- |
| nautechsystems/nautilus_trader | 32K | Rust + Python | LGPL-3.0 | **Chosen engine.** Event-driven backtest + live with the same strategy code; OKX adapter (perps, futures, L2 book, `OKXEnvironment.DEMO` routes to OKX demo trading) |
| okxapi/python-okx | 863 | Python | none stated | Official OKX v5 SDK; `flag="1"` = demo trading. Use for data download scripts |
| imikerussell/beebots | 342 | TypeScript | MIT | Jev + OKX perps, paper by default. **Live result: -21.4% in 30 days on $999 (25 Sep to 26 Oct 2026); 200K coin-flip bots did better.** Reference for what not to do and for its risk caps |
| jarrodwatts/jev-trader | 3.2K | TypeScript | MIT | Jev market maker on Monad DEX (not OKX); good Jev call patterns (order book snapshot to probabilities in ~81 ms) |
| OpenByteInc/QuantDinger | 14K | Python | Apache-2.0 | Full "agentic trading OS"; too big to build on, useful to read |
| AtticusG3/okx-jev-desk | 0 | TypeScript | none | Jev + OKX desk; unproven |

What the sources agree on:
- **Jev fails as a direction oracle.** beebots overfit to micro-momentum (bought local tops, sold local bottoms), sized risk on the first fill not the aggregate, and bled fees. One cited test put Jev at a 48.4% hit rate on ~298K intraday direction calls, worse than a coin flip before fees. A Gemini vision forex bot blew a $10K funded account while writing persuasive rationales that contradicted its own trades.
- **Jev works defensively:** regime labels, toxic flow, "should we stand aside", plan-vs-rationale audits. Market math and risk limits stay in deterministic code.
- Recommended layering: deterministic state engine (all arithmetic) -> Jev judgment battery (one `POST /v1/systemone` call, many typed questions) -> local policy engine (thresholds) -> un-overridable risk firewall.
- OKX gotcha: sizing isolated-margin perps at theoretical max triggers **Error 51008 (insufficient margin)** because of fee holds; keep a 3% buffer (usable = available margin x 0.97).

## Recommended Direction

Build **direction A**: CatBoost gives the trade direction, Jev only gates it. A CatBoost model trained on OKX features (OHLCV returns and volatility, order book imbalance, funding rate, open interest, basis, plus daily market cap / BTC dominance as slow context) outputs P(up) over a 1h-4h horizon. Jev answers a small typed battery per decision: `regime` (Choice: trending / mean_reverting / high_vol / crisis), `news_event_risk` (Noul over the last N headlines), `setup_quality` (Score 0-3). A trade fires only when CatBoost confidence clears its threshold **and** Jev does not veto. Deterministic code owns sizing, stops and the kill switch.

This plays to strengths Jev lacks and Oguz already has: 69 Kaggle notebooks with CatBoost, honest out-of-sample validation habits, Python. The 1h-4h horizon makes Jev's latency irrelevant and keeps fees small relative to the expected move, which is what killed beebots' high-frequency loop.

From day 1, **log every Jev call and its inputs** to a table. That builds the dataset for direction C (Jev outputs as CatBoost features) in 3-6 months without leakage; it cannot be backfilled honestly. Fallback if raw direction turns out unlearnable: direction B, meta-labeling (a simple rule picks the side, CatBoost predicts whether the trade hits TP before SL).

## Staged Gates (each must pass before the next starts)

| Stage | What | Pass gate | Money at risk |
| --- | --- | --- | --- |
| 0. Data | Download 2-3 years of OKX BTC-USDT-SWAP + ETH-USDT-SWAP candles, funding, OI; record live L2 snapshots going forward | Clean, gap-checked parquet store | 0 |
| 1. Model | CatBoost with purged walk-forward CV, no Jev | Out-of-sample net of fees + funding + slippage: profit factor > 1.2 over >= 12 months, beats buy-and-hold and a coin-flip baseline | 0 |
| 2. Engine | Same model inside a NautilusTrader strategy, backtested | Nautilus result matches Stage 1 within tolerance (catches leakage/bar-alignment bugs) | 0 |
| 3. Demo A/B | OKX demo trading, forward only, two arms: model alone vs model + Jev gate | >= 8 weeks; gated arm beats ungated on net PnL and max drawdown; Jev cost per trade recorded | Jev fees only |
| 4. Live small | Real account, $500, 1x, same firewall | 4 weeks within demo's drawdown envelope | $500 |
| 5. Live scale | Up to $2K, max 3x | Only if Stage 4 holds | <= $2K |

## Key Assumptions to Validate

- [ ] **CatBoost has an edge after costs at 1h-4h.** The make-or-break assumption. Tested in Stage 1 for free. If it fails, stop or switch to meta-labeling; do not "fix" it with Jev.
- [ ] **The Jev gate adds lift, not noise.** Only testable forward (Stage 3 A/B). Historical news through Jev leaks the future, so no backtest of the news gate counts.
- [ ] **OKX demo fills are close to live fills.** Demo liquidity differs; Stage 4 is deliberately tiny to measure the gap.
- [ ] **OKX historical data is enough.** Confirm what OKX's historical data download offers (candles, trades, funding, order book depth) and how far back; order book history may need live recording or a paid source (e.g. Tardis.dev).
- [ ] **NautilusTrader's OKX adapter covers what we need** (USDT-margined perps, isolated margin, demo env, funding events). Verify against current docs before Stage 2.
- [ ] **Jev's API cost and rate limits fit the loop** (one battery call per 1h bar per instrument is tiny; confirm pricing at jev-ai.pro, already used by jev-job-triage-layer (sibling repo `../jev-job-triage-layer`)).

## MVP Scope

In:
- Python repo `okx-jev-trading-lab` (new, private at first): data downloader (python-okx), feature builder, CatBoost walk-forward notebook, results report.
- Two instruments: BTC-USDT-SWAP, ETH-USDT-SWAP. One horizon (start with 1h).
- Stage 0 + Stage 1 only. Jev is not called in the MVP.

Out of the MVP: Nautilus integration, Jev calls, news feed, any exchange keys. They start only after Stage 1 passes.

## Not Doing (and Why)

- **Jev as the direction oracle** ; already tested by others and lost money; kept only as a possible control arm.
- **Forking beebots** ; TypeScript, prompt-driven direction, and it lost money; read it for risk caps, don't build on it.
- **High-frequency / market making** ; fee drag and latency races are where retail loses; 1h-4h horizon only.
- **More than 2 instruments or any altcoin** ; thin books, manipulation, noisy features; add only after the BTC/ETH result is real.
- **Leverage above 3x or cross margin** ; a single liquidation erases months of edge; isolated margin, 3% buffer, hard daily-loss and drawdown kill switch.
- **Backtesting the news gate** ; lookahead leakage makes any result fake; news is forward-only.
- **LLM-written trade rationales** ; persuasive text that contradicts the trade is a documented failure mode; decisions stay typed (Noul/Choice/Score) and numeric.

## Open Questions

- Which news source: CryptoPanic API (free tier), RSS, or X lists? Matters for Stage 3 only.
- Where does it run 24/7 for Stage 3+: the Mac Mini M4 (Tailscale, as with ai-decision-room) or a small VPS near OKX's servers?
- Is this also a YouTube series? Natural fit for the classical ML bucket ("Can CatBoost beat a coin flip on crypto futures?"), and an honest negative result is still an episode. Decide after Stage 1.
- OKX account region (EEA vs global) affects which perps and demo features are available; confirm before Stage 3.

## File Locations

Companion idea: `C:SERSOGUZSOURCE
EPOSOGUZ_GITHUB_SUMMARYDOCSIDEASJEV-JOB-TRIAGE-LAYER.MD` (same Jev API, already integrated)
Implementation repo (to create): `C:\Users\oguz\source\repos\okx-jev-trading-lab\`
Research notebook: Gemini Notebook "Autonomous Trading with Jev AI and OKX" (`https://notebook.google.com/notebook/2c030967-6106-4c8b-8fb9-4bd89924732f`)
