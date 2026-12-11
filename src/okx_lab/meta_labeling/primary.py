"""Pre-registered momentum rules for the trade side."""

from collections.abc import Mapping
from typing import Literal

Side = Literal[-1, 1]
RETURN_FEATURES = {"momentum_24h": "return_24h", "momentum_168h": "return_168h"}


def primary_side(rule: str, features: Mapping[str, float | int | None]) -> Side | None:
    value = features[RETURN_FEATURES[rule]]
    if value is None or value == 0:
        return None
    return 1 if value > 0 else -1
