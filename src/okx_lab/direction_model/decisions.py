"""Apply the provisional decision policy using model outputs only."""

from .splits import CLASS_NAMES

PROVISIONAL_TAU = 0.45
INFORMATIONAL_GRID = (0.40, 0.45, 0.50, 0.55, 0.60)


def decide(probabilities: tuple[float, ...], available: bool,
           tau: float = PROVISIONAL_TAU) -> tuple[str, str | None]:
    if not available:
        return "abstain", "unavailable_candle"
    maximum = max(probabilities)
    if probabilities.count(maximum) != 1:
        return "abstain", "tie"
    candidate = CLASS_NAMES[probabilities.index(maximum)]
    if candidate == "no_trade":
        return "abstain", "no_trade_argmax"
    if maximum < tau:
        return "abstain", "below_threshold"
    return candidate, None
