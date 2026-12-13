"""Prediction leaderboard: which event types, horizons and models have been most reliable.

Groups with fewer than ``MIN_RANK_N`` scored forecasts are listed separately and never
ranked. Ranking uses the lower bound of the 95% Wilson interval of accuracy, so a high rate
on few forecasts does not outrank a slightly lower rate on many.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from newsintel.calendar.catalogue import BY_CODE
from newsintel.intel._stats import wilson_lower
from newsintel.learning.performance import brier_skill
from newsintel.stats.metrics import CLASSES, calibration

MIN_RANK_N = 30
DIMENSIONS = {"event_type": "type_code", "category": "category", "horizon": "horizon",
              "model": "model_label"}


@dataclass
class Entry:
    key: str
    n: int
    accuracy: float | None
    accuracy_lower_95: float | None
    directional_accuracy: float | None
    directional_n: int
    brier_skill: float | None
    calibration_error: float | None
    mean_confidence: float | None


@dataclass
class Board:
    dimension: str
    ranked: list[Entry] = field(default_factory=list)       # best first
    insufficient: list[Entry] = field(default_factory=list)

    @property
    def best(self) -> list[Entry]:
        return self.ranked[:5]

    @property
    def worst(self) -> list[Entry]:
        return sorted(self.ranked, key=lambda e: e.accuracy)[:5]


def filter_frame(frame: pd.DataFrame, start: pd.Timestamp | None = None,
                 end: pd.Timestamp | None = None,
                 type_codes: list[str] | None = None) -> pd.DataFrame:
    out = frame
    if start is not None:
        out = out[out["release_utc"] >= start]
    if end is not None:
        out = out[out["release_utc"] < end]
    if type_codes:
        out = out[out["type_code"].isin(type_codes)]
    return out


def _entry(key: str, group: pd.DataFrame) -> Entry:
    ok = group[group["status"] == "ok"]
    n = len(ok)
    probs = [{"LONG": r.p_long, "SHORT": r.p_short, "NEUTRAL": r.p_neutral}
             for r in ok.itertuples(index=False)]
    outcomes = list(ok["outcome"])
    predicted = [max(CLASSES, key=lambda c: p[c]) for p in probs]
    hits = sum(p == o for p, o in zip(predicted, outcomes, strict=True))
    directional = [(p, o) for p, o in zip(predicted, outcomes, strict=True)
                   if p != "NEUTRAL" and o != "NEUTRAL"]
    conf = ok["confidence"].dropna()
    return Entry(
        key, n, hits / n if n else None, wilson_lower(hits, n),
        sum(p == o for p, o in directional) / len(directional) if directional else None,
        len(directional), brier_skill(probs, outcomes),
        calibration(probs, outcomes)[1] if n else None,
        float(conf.mean()) if len(conf) else None)


def build(frame: pd.DataFrame, dimension: str) -> Board:
    column = DIMENSIONS[dimension]
    frame = frame.copy()
    frame["category"] = frame["type_code"].map(
        lambda c: BY_CODE[c].category if c in BY_CODE else "other")
    board = Board(dimension)
    for key, group in frame.groupby(column, sort=True):
        entry = _entry(str(key), group)
        (board.ranked if entry.n >= MIN_RANK_N else board.insufficient).append(entry)
    board.ranked.sort(key=lambda e: e.accuracy_lower_95, reverse=True)
    board.insufficient.sort(key=lambda e: -e.n)
    return board


def leaderboard(frame: pd.DataFrame, **filters) -> dict[str, Board]:
    """All boards for a (filtered) frame of evaluated forecasts."""
    data = filter_frame(frame, **filters)
    return {dim: build(data, dim) for dim in DIMENSIONS}
