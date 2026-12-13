"""Statistical reaction model and per-event statistics.

Direction probabilities for an event type and horizon are empirical frequencies shrunk
towards the pooled frequencies of all events at that horizon (a Dirichlet prior worth
``PRIOR_WEIGHT`` observations). With few observations the forecast stays close to the
general base rate instead of jumping to extremes.

Sample-size gates:
- fewer than MIN_SAMPLE comparable events: INSUFFICIENT DATA, no probabilities;
- fewer than RELIABLE_SAMPLE: probabilities shown, marked as not statistically reliable.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from newsintel.stats.metrics import CLASSES

MIN_SAMPLE = 8
RELIABLE_SAMPLE = 30
PRIOR_WEIGHT = 10.0
HORIZONS = (5, 15, 30, 60, 120, 240)


@dataclass
class HorizonStats:
    type_code: str
    horizon: int
    n: int
    counts: dict[str, int]
    mean_move_usd: float | None
    mean_move_pct: float | None
    mean_abs_move_usd: float | None
    median_abs_move_usd: float | None
    mean_up_move_usd: float | None     # average of LONG reactions
    mean_down_move_usd: float | None   # average of SHORT reactions
    mean_range_usd: float | None
    mean_abs_move_atr: float | None    # |move| / pre-event ATR, comparable across regimes
    p_large_spike: float | None        # share of |move| > 2 x neutral band
    p_reversal: float | None           # 5-minute direction reversed at this horizon
    p_continuation: float | None
    reliable: bool


@dataclass
class Forecast:
    type_code: str
    horizon: int
    sample_size: int
    probabilities: dict[str, float] | None
    insufficient_reason: str | None = None
    reliable: bool = False
    expected_abs_move_usd: float | None = None
    expected_move_usd: float | None = None
    expected_range_usd: float | None = None
    p_large_spike: float | None = None
    p_reversal: float | None = None
    p_continuation: float | None = None
    notes: list[str] = field(default_factory=list)


def _mean(s: pd.Series) -> float | None:
    s = s.dropna()
    return None if s.empty else float(s.mean())


def horizon_stats(frame: pd.DataFrame, type_code: str, horizon: int) -> HorizonStats:
    sub = frame[(frame["type_code"] == type_code) & (frame["horizon"] == horizon)]
    counts = {c: int((sub["direction"] == c).sum()) for c in CLASSES}
    n = len(sub)
    abs_move = sub["move_usd"].abs()
    p_spike = float((abs_move > 2 * sub["band"]).mean()) if n else None
    reversal = continuation = None
    if n and horizon != 5:
        first = frame[(frame["type_code"] == type_code) & (frame["horizon"] == 5)]
        joined = sub.merge(first[["event_id", "direction"]], on="event_id", suffixes=("", "_5"))
        decided = joined[(joined["direction"] != "NEUTRAL") & (joined["direction_5"] != "NEUTRAL")]
        if len(decided):
            reversal = float((decided["direction"] != decided["direction_5"]).mean())
            continuation = 1.0 - reversal
    return HorizonStats(
        type_code, horizon, n, counts,
        _mean(sub["move_usd"]), _mean(sub["move_pct"]), _mean(abs_move),
        float(abs_move.median()) if n else None,
        _mean(sub.loc[sub["direction"] == "LONG", "move_usd"]),
        _mean(sub.loc[sub["direction"] == "SHORT", "move_usd"]),
        _mean(sub["range_usd"]),
        _mean(abs_move / sub["pre_atr_1h"]),
        p_spike, reversal, continuation, n >= RELIABLE_SAMPLE,
    )


def regime_breakdown(frame: pd.DataFrame, type_code: str, horizon: int,
                     regime_column: str) -> list[HorizonStats]:
    """Statistics of one event type split by a regime label (each with its sample size)."""
    out = []
    sub = frame[frame["type_code"] == type_code]
    for label, part in sub.groupby(regime_column):
        stats = horizon_stats(part, type_code, horizon)
        stats.type_code = f"{type_code}|{regime_column}={label}"
        out.append(stats)
    return out


class StatisticalModel:
    """Frequencies per event type and horizon, fitted on reactions known before a cutoff."""

    name = "statistical"
    uses_features = False

    def __init__(self, prior_weight: float = PRIOR_WEIGHT) -> None:
        self.prior_weight = prior_weight
        self.frame: pd.DataFrame | None = None
        self.priors: dict[int, dict[str, float]] = {}
        self._by_type: dict[str, pd.DataFrame] = {}
        self._stats: dict[tuple[str, int], HorizonStats] = {}

    def fit(self, frame: pd.DataFrame) -> StatisticalModel:
        self.frame = frame
        self.priors = {}
        self._by_type = {str(k): g for k, g in frame.groupby("type_code", sort=False)}
        self._stats = {}
        for h in HORIZONS:
            sub = frame[frame["horizon"] == h]
            if len(sub):
                self.priors[h] = {c: float((sub["direction"] == c).mean()) for c in CLASSES}
        return self

    def stats(self, type_code: str, horizon: int) -> HorizonStats:
        """Statistics of one event type and horizon in the fitted frame (cached)."""
        assert self.frame is not None, "fit() first"
        key = (type_code, horizon)
        if key not in self._stats:
            sub = self._by_type.get(type_code, self.frame.iloc[0:0])
            self._stats[key] = horizon_stats(sub, type_code, horizon)
        return self._stats[key]

    def forecast(self, type_code: str, horizon: int, current_atr_1h: float | None = None
                 ) -> Forecast:
        stats = self.stats(type_code, horizon)
        if stats.n < MIN_SAMPLE or horizon not in self.priors:
            return Forecast(type_code, horizon, stats.n, None,
                            insufficient_reason=f"{stats.n} comparable events; at least "
                                                f"{MIN_SAMPLE} are needed")
        prior = self.priors[horizon]
        a = self.prior_weight
        raw = {c: (stats.counts[c] + a * prior[c]) / (stats.n + a) for c in CLASSES}
        total = sum(raw.values())
        probs = {c: raw[c] / total for c in CLASSES}
        probs["NEUTRAL"] = max(0.0, 1.0 - probs["LONG"] - probs["SHORT"])
        fc = Forecast(type_code, horizon, stats.n, probs, reliable=stats.reliable,
                      p_large_spike=stats.p_large_spike, p_reversal=stats.p_reversal,
                      p_continuation=stats.p_continuation)
        if stats.mean_abs_move_atr is not None and current_atr_1h:
            fc.expected_abs_move_usd = stats.mean_abs_move_atr * current_atr_1h
            fc.notes.append("expected move scaled by the current 1h ATR")
        else:
            fc.expected_abs_move_usd = stats.mean_abs_move_usd
        fc.expected_move_usd = (probs["LONG"] * (stats.mean_up_move_usd or 0.0)
                                + probs["SHORT"] * (stats.mean_down_move_usd or 0.0))
        fc.expected_range_usd = stats.mean_range_usd
        if not stats.reliable:
            fc.notes.append(f"only {stats.n} comparable events: not statistically reliable")
        return fc


def known_before(frame: pd.DataFrame, t: pd.Timestamp) -> pd.DataFrame:
    """Rows whose outcome was fully observed before ``t`` (leakage guard)."""
    return frame[frame["known_at"] <= t]


def as_array(probs: dict[str, float]) -> np.ndarray:
    return np.array([probs[c] for c in CLASSES])
