"""Classification diagnostics restricted to development predictions."""

from math import fsum, log

from .decisions import PROVISIONAL_TAU, decide
from .splits import CLASS_NAMES

FLOOR = 1e-15


def score_development(rows: list[dict], tau: float = PROVISIONAL_TAU) -> dict:
    if any(row["phase"] != "development" for row in rows):
        raise ValueError("Classification diagnostics accept development rows only")
    losses, baseline_losses = [], []
    trades = scored_trades = hits = 0
    for row in rows:
        decision, _ = decide(row["probabilities"], row["available"], tau)
        trade = decision != "abstain"
        trades += trade
        if row["label_status"] != "valid":
            continue
        idx = CLASS_NAMES.index(row["label"])
        losses.append(-log(max(FLOOR, row["probabilities"][idx])))
        baseline_losses.append(-log(max(FLOOR, row["baseline"][idx])))
        scored_trades += trade
        hits += trade and decision == row["label"]
    scored_rows = len(losses)
    return {
        "tau": tau, "rows": len(rows), "scored_rows": scored_rows, "trades": trades,
        "abstentions": len(rows) - trades, "trade_coverage": trades / len(rows) if rows else None,
        "log_loss": fsum(losses) / scored_rows if scored_rows else None,
        "baseline_log_loss": fsum(baseline_losses) / scored_rows if scored_rows else None,
        "scored_trades": scored_trades, "trades_without_valid_label": trades - scored_trades,
        "correct_directional_trades": hits, "hit_rate": hits / scored_trades if scored_trades else None,
    }
