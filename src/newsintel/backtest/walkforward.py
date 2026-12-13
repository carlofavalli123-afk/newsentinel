"""Walk-forward evaluation: every forecast uses only reactions fully observed before the
event it forecasts. Events are processed in time order; nothing from the future is mixed in.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import pandas as pd

from newsintel.stats.metrics import MetricsReport, evaluate
from newsintel.stats.model import HORIZONS, known_before

ModelFactory = Callable[[], object]


@dataclass
class BacktestRow:
    event_id: int
    type_code: str
    release_utc: pd.Timestamp
    horizon: int
    sample_size: int
    probabilities: dict[str, float] | None
    outcome: str
    pre_atr_1h: float | None = None


@dataclass
class BacktestResult:
    model: str
    rows: list[BacktestRow] = field(default_factory=list)
    skipped_insufficient: int = 0

    def report(self, horizon: int | None = None, type_code: str | None = None,
               start: pd.Timestamp | None = None) -> MetricsReport:
        rows = [r for r in self.rows if r.probabilities is not None
                and (horizon is None or r.horizon == horizon)
                and (type_code is None or r.type_code == type_code)
                and (start is None or r.release_utc >= start)]
        return evaluate([r.probabilities for r in rows], [r.outcome for r in rows])


def walk_forward(frame: pd.DataFrame, factory: ModelFactory,
                 min_train_rows: int = 50, start: pd.Timestamp | None = None,
                 refit_rows: int = 1,
                 on_progress: Callable[[int, int], None] | None = None) -> BacktestResult:
    """Evaluate ``factory()`` models out of sample over ``frame`` (a reaction dataset).

    The model is refitted once at least ``refit_rows`` new outcomes are known; between
    refits it keeps using an older fit, which is still strictly out of sample.
    ``on_progress(done, total)`` is called after each event; it may raise to stop the run.
    """
    model_name = getattr(factory(), "name", "model")
    result = BacktestResult(model_name)
    events = (frame[["event_id", "type_code", "release_utc"]].drop_duplicates("event_id")
              .sort_values("release_utc"))
    if start is not None:
        events = events[events["release_utc"] >= start]
    cache_time, model = None, None
    total = len(events)
    for done, ev in enumerate(events.itertuples(index=False), start=1):
        if on_progress is not None:
            on_progress(done - 1, total)
        train = known_before(frame, ev.release_utc)
        if len(train) < min_train_rows:
            continue
        if cache_time is None or len(train) - cache_time >= refit_rows:
            model = factory().fit(train)
            cache_time = len(train)
        targets = frame[frame["event_id"] == ev.event_id]
        if hasattr(model, "precompute"):
            model.precompute(targets)       # features only; outcomes are never passed on
        for h in HORIZONS:
            row = targets[targets["horizon"] == h]
            if row.empty:
                continue
            atr = row["pre_atr_1h"].iloc[0]
            fc = model.forecast(ev.type_code, h, None if pd.isna(atr) else float(atr),
                                **({"row": row.iloc[0]} if getattr(model, "uses_features", False)
                                   else {}))
            if fc.probabilities is None:
                result.skipped_insufficient += 1
            result.rows.append(BacktestRow(ev.event_id, ev.type_code, ev.release_utc, h,
                                           fc.sample_size, fc.probabilities,
                                           row["direction"].iloc[0],
                                           None if pd.isna(atr) else float(atr)))
    if on_progress is not None:
        on_progress(total, total)
    return result
