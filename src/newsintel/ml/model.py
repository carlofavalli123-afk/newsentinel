"""Machine-learning reaction model.

A multinomial logistic regression on features known before each release. It is small and
regularised on purpose: with a few thousand labelled reactions, a simple model that is
well calibrated beats a complex one that overfits.

Leakage prevention: the model only ever reads the columns in FEATURES. None of them uses
the released value, the surprise, or any price after the release time.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from newsintel.stats.metrics import CLASSES
from newsintel.stats.model import MIN_SAMPLE, Forecast, StatisticalModel

NUMERIC = ("horizon", "pre_atr_1h", "pre_trend_5d_pct", "pre_dxy_5d_pct", "theory_sign",
           "expected_change", "release_hour_utc")
CATEGORICAL = ("type_code", "category", "importance", "trend_regime", "dxy_regime",
               "inflation_regime", "rate_regime", "fed_regime")
FEATURES = NUMERIC + CATEGORICAL
FORBIDDEN = {"actual", "surprise", "change_vs_previous", "move_usd", "move_pct", "range_usd",
             "max_up_usd", "max_down_usd", "direction", "known_at"}
MIN_TRAIN_ROWS = 300


def add_features(frame: pd.DataFrame) -> pd.DataFrame:
    """Pre-release features. ``expected_change`` is consensus minus previous, both known
    before the release; it is missing when no consensus was captured."""
    out = frame.copy()
    out["expected_change"] = out["consensus"] - out["previous"] if "consensus" in out else np.nan
    out["release_hour_utc"] = pd.to_datetime(out["release_utc"], utc=True).dt.hour
    for col in CATEGORICAL:
        if col not in out:
            out[col] = "unknown"
        out[col] = out[col].fillna("unknown").astype(str)
    for col in NUMERIC:
        if col not in out:
            out[col] = np.nan
        out[col] = pd.to_numeric(out[col], errors="coerce")
    return out


def _pipeline() -> Pipeline:
    pre = ColumnTransformer([
        ("num", Pipeline([("impute", SimpleImputer(strategy="median",
                                                   keep_empty_features=True)),
                          ("scale", StandardScaler())]), list(NUMERIC)),
        ("cat", OneHotEncoder(handle_unknown="ignore", min_frequency=5), list(CATEGORICAL)),
    ])
    # Regularisation strength 1/0.3; scikit-learn 1.10 renamed C to alpha (= 1/C).
    strength = {"alpha": 1 / 0.3} if "alpha" in LogisticRegression().get_params() else {"C": 0.3}
    clf = LogisticRegression(max_iter=2000, **strength)
    return Pipeline([("pre", pre), ("clf", clf)])


class MLModel:
    """Fits on a reaction dataset; forecasts use the statistical model for magnitudes."""

    name = "ml-logreg"
    uses_features = True

    def __init__(self) -> None:
        self.pipeline: Pipeline | None = None
        self.stat = StatisticalModel()
        self.train_rows = 0
        self._batch: dict = {}

    def precompute(self, rows: pd.DataFrame) -> None:
        """Predict a batch of feature rows at once (keyed by index); ``forecast`` reuses it."""
        self._batch = {}
        if self.trained and len(rows):
            self._batch = dict(zip(rows.index, self.predict_proba(rows), strict=True))

    def fit(self, frame: pd.DataFrame) -> MLModel:
        self.stat.fit(frame)
        self._batch = {}
        self.train_rows = len(frame)
        data = add_features(frame)
        if len(data) < MIN_TRAIN_ROWS or data["direction"].nunique() < len(CLASSES):
            self.pipeline = None
            return self
        self.pipeline = _pipeline().fit(data[list(FEATURES)], data["direction"])
        return self

    @property
    def trained(self) -> bool:
        return self.pipeline is not None

    def predict_proba(self, rows: pd.DataFrame) -> list[dict[str, float]]:
        assert self.pipeline is not None
        data = add_features(rows)
        probs = self.pipeline.predict_proba(data[list(FEATURES)])
        classes = list(self.pipeline.classes_)
        out = []
        for p in probs:
            d = {c: float(p[classes.index(c)]) for c in CLASSES}
            d["NEUTRAL"] = max(0.0, 1.0 - d["LONG"] - d["SHORT"])
            out.append(d)
        return out

    def forecast(self, type_code: str, horizon: int, current_atr_1h: float | None = None,
                 row: pd.Series | None = None) -> Forecast:
        base = self.stat.forecast(type_code, horizon, current_atr_1h)
        n = self.stat.stats(type_code, horizon).n if self.stat.frame is not None else 0
        if not self.trained or row is None:
            return Forecast(type_code, horizon, n, None,
                            insufficient_reason=f"ML model needs {MIN_TRAIN_ROWS} training rows")
        if n < MIN_SAMPLE:
            return Forecast(type_code, horizon, n, None,
                            insufficient_reason=f"{n} comparable events; at least "
                                                f"{MIN_SAMPLE} are needed")
        cached = self._batch.get(row.name)
        if cached is not None and row.get("type_code") == type_code \
                and row.get("horizon") == horizon:
            probs = dict(cached)
        else:
            frame = row.to_frame().T.copy()
            frame["type_code"], frame["horizon"] = type_code, horizon
            probs = self.predict_proba(frame)[0]
        base.probabilities = probs
        base.notes = [n for n in base.notes if "reliable" in n] + ["ML probabilities"]
        return base
