"""Hybrid model: a weighted blend of the statistical and ML probabilities.

The blend weight is part of the model version (``ml_weight``); self-learning only promotes
a new weight when it improves out-of-sample results. When the ML model cannot forecast
(too little data), the statistical forecast is used alone and the agreement is unknown.
"""

from __future__ import annotations

import pandas as pd

from newsintel.ml.model import MLModel
from newsintel.stats.metrics import CLASSES
from newsintel.stats.model import Forecast, StatisticalModel


def agreement(a: dict[str, float], b: dict[str, float]) -> float:
    """1 minus the total variation distance between two forecasts (1 = identical)."""
    return 1.0 - 0.5 * sum(abs(a[c] - b[c]) for c in CLASSES)


class HybridModel:
    uses_features = True

    def __init__(self, ml_weight: float = 0.5) -> None:
        if not 0.0 <= ml_weight <= 1.0:
            raise ValueError("ml_weight must be in [0, 1]")
        self.ml_weight = ml_weight
        self.stat = StatisticalModel()
        self.ml = MLModel()
        self.name = f"hybrid-w{ml_weight:.2f}"
        self.last_agreement: float | None = None

    def fit(self, frame: pd.DataFrame) -> HybridModel:
        self.stat.fit(frame)
        if self.ml_weight > 0:
            self.ml.fit(frame)
        return self

    def precompute(self, rows: pd.DataFrame) -> None:
        if self.ml_weight > 0:
            self.ml.precompute(rows)

    def forecast(self, type_code: str, horizon: int, current_atr_1h: float | None = None,
                 row: pd.Series | None = None) -> Forecast:
        base = self.stat.forecast(type_code, horizon, current_atr_1h)
        self.last_agreement = None
        if base.probabilities is None or self.ml_weight == 0 or not self.ml.trained:
            return base
        ml = self.ml.forecast(type_code, horizon, current_atr_1h, row)
        if ml.probabilities is None:
            base.notes.append("ML model unavailable for this forecast")
            return base
        w = self.ml_weight
        blended = {c: (1 - w) * base.probabilities[c] + w * ml.probabilities[c] for c in CLASSES}
        blended["NEUTRAL"] = max(0.0, 1.0 - blended["LONG"] - blended["SHORT"])
        self.last_agreement = agreement(base.probabilities, ml.probabilities)
        base.probabilities = blended
        stats = self.stat.stats(type_code, horizon)
        base.expected_move_usd = (blended["LONG"] * (stats.mean_up_move_usd or 0.0)
                                  + blended["SHORT"] * (stats.mean_down_move_usd or 0.0))
        base.notes.append(f"blend of statistical and ML forecasts (ML weight {w:.2f})")
        return base


def build_model(kind: str, params: dict) -> object:
    if kind == "statistical":
        return StatisticalModel(prior_weight=float(params.get("prior_weight", 10.0)))
    if kind in ("hybrid", "ml"):
        return HybridModel(ml_weight=float(params.get("ml_weight", 0.5)))
    raise ValueError(f"unknown model kind {kind}")
