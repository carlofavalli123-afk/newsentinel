"""Retraining assessment: replace the active model only when the evidence says so.

While the application is open, at most once a week (or sooner once 25 new events have been
measured) every candidate configuration is replayed with the walk-forward backtest over the
reaction history known at that moment. A candidate replaces the active model only if its
out-of-sample log loss is better on the same forecasts with a paired t statistic above 2,
measured over at least 200 events of the last two years (all earlier history is still used
for training). Everything is recorded: the dataset version, each
candidate, its training run and the reason it was promoted or rejected. Nothing is deleted;
a replaced model can be re-activated with :func:`newsintel.learning.registry.rollback`.
"""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import pandas as pd

from newsintel.backtest.walkforward import BacktestResult, walk_forward
from newsintel.learning import performance, registry
from newsintel.ml.hybrid import build_model
from newsintel.stats.dataset import load_reaction_frame
from newsintel.stats.metrics import EPS
from newsintel.stats.model import known_before
from newsintel.sync.engine import Cancelled
from newsintel.timeutil import to_utc_iso, utc_now_iso

INTERVAL = timedelta(days=7)
NEW_EVENTS_TRIGGER = 25
MIN_PAIRED_EVENTS = 200
T_THRESHOLD = 2.0
REFIT_ROWS = 120
MIN_TRAIN_ROWS = 50
WINDOW = timedelta(days=730)    # candidates are compared on the last two years of events

CANDIDATES: tuple[tuple[str, dict], ...] = (
    ("statistical", registry.BASELINE_PARAMS),
    ("hybrid", {"ml_weight": 0.3, "reaction_method": "r1"}),
    ("hybrid", {"ml_weight": 0.6, "reaction_method": "r1"}),
)


@dataclass
class Comparison:
    candidate: str
    n_events: int
    mean_improvement: float | None     # mean log-loss reduction per event (positive = better)
    t_stat: float | None
    promote: bool
    reason: str


@dataclass
class AssessmentResult:
    ran: bool
    reason: str
    dataset_label: str | None = None
    comparisons: list[Comparison] = field(default_factory=list)
    promoted: str | None = None


def _same_config(kind: str, params: dict, version: registry.ModelVersion) -> bool:
    keys = {"prior_weight", "ml_weight"}
    return kind == version.kind and all(params.get(k) == version.params.get(k) for k in keys)


def candidates_for(active: registry.ModelVersion) -> list[tuple[str, dict]]:
    return [(k, p) for k, p in CANDIDATES if not _same_config(k, p, active)]


def _last_run(conn: sqlite3.Connection) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM training_runs ORDER BY id DESC LIMIT 1").fetchone()


def is_due(conn: sqlite3.Connection, now: datetime, frame: pd.DataFrame | None = None
           ) -> tuple[bool, str]:
    last = _last_run(conn)
    if last is None:
        return True, "no previous assessment"
    started = pd.Timestamp(last["started_at_utc"])
    if pd.Timestamp(now) - started >= INTERVAL:
        return True, "weekly assessment"
    if frame is None:
        frame = known_before(load_reaction_frame(conn), pd.Timestamp(now))
    previous_events = json.loads(last["report_json"] or "{}").get("dataset_events", 0)
    new = frame["event_id"].nunique() - previous_events
    if new >= NEW_EVENTS_TRIGGER:
        return True, f"{new} new events measured"
    return False, f"next assessment after {to_utc_iso((started + INTERVAL).to_pydatetime())}" \
                  f" or {NEW_EVENTS_TRIGGER - new} more events"


def register_dataset(conn: sqlite3.Connection, frame: pd.DataFrame, cutoff: datetime) -> int:
    cols = ["event_id", "horizon", "direction", "move_usd", "release_utc"]
    canonical = frame[cols].sort_values(["event_id", "horizon"]).to_csv(index=False)
    digest = hashlib.sha256(canonical.encode()).hexdigest()
    label = f"ds-{cutoff:%Y%m%dT%H%MZ}-{digest[:8]}"
    conn.execute(
        "INSERT OR IGNORE INTO dataset_versions(label, data_cutoff_utc, row_count, content_hash,"
        " created_at_utc) VALUES (?,?,?,?,?)",
        (label, to_utc_iso(cutoff), len(frame), digest, utc_now_iso()))
    return conn.execute("SELECT id FROM dataset_versions WHERE label=?", (label,)).fetchone()[0]


def _event_log_losses(result: BacktestResult) -> dict[int, float]:
    """Mean log loss per event (its horizons are not independent, so events are the unit)."""
    per: dict[int, list[float]] = {}
    for r in result.rows:
        if r.probabilities is None:
            continue
        per.setdefault(r.event_id, []).append(-math.log(max(r.probabilities[r.outcome], EPS)))
    return {e: sum(v) / len(v) for e, v in per.items()}


def compare(active: BacktestResult, candidate: BacktestResult, label: str) -> Comparison:
    a, c = _event_log_losses(active), _event_log_losses(candidate)
    common = sorted(set(a) & set(c))
    diffs = [a[e] - c[e] for e in common]
    n = len(diffs)
    if n < 2:
        return Comparison(label, n, None, None, False, "too few paired events")
    mean = sum(diffs) / n
    var = sum((d - mean) ** 2 for d in diffs) / (n - 1)
    t = mean / math.sqrt(var / n) if var > 0 else (math.inf if mean > 0 else 0.0)
    if n < MIN_PAIRED_EVENTS:
        return Comparison(label, n, mean, t, False,
                          f"only {n} paired events (minimum {MIN_PAIRED_EVENTS})")
    if t <= T_THRESHOLD:
        return Comparison(label, n, mean, t, False,
                          f"improvement not significant (t={t:.2f}, needs > {T_THRESHOLD})")
    return Comparison(label, n, mean, t, True, f"better out of sample (t={t:.2f}, n={n})")


def _summary(result: BacktestResult) -> dict:
    report = performance.build_report(performance.backtest_frame(result))
    keep = ("n", "insufficient_data", "accuracy", "directional_accuracy", "brier",
            "brier_skill", "log_loss", "calibration_error")
    return {"overall": {k: report["overall"].get(k) for k in keep},
            "by_horizon": {h: {k: m.get(k) for k in keep}
                           for h, m in report["by_horizon"].items()}}


def assess(conn: sqlite3.Connection, now: datetime, force: bool = False,
           on_step: Callable[[], None] | None = None,
           check_cancelled: Callable[[], None] | None = None) -> AssessmentResult:
    """Run the assessment. ``check_cancelled`` may raise to stop it; nothing is written
    until every replay has finished, so a stopped assessment leaves no partial records."""
    step = on_step or (lambda: None)
    stop = check_cancelled or (lambda: None)
    active = registry.ensure_baseline(conn)
    frame = known_before(load_reaction_frame(conn), pd.Timestamp(now))
    due, why = is_due(conn, now, frame)
    if not (due or force):
        return AssessmentResult(False, why)
    window_start = pd.Timestamp(now) - WINDOW
    in_window = frame.loc[frame["release_utc"] >= window_start, "event_id"].nunique()
    if in_window < MIN_PAIRED_EVENTS:
        return AssessmentResult(False, f"only {in_window} measured events in the last two years;"
                                f" at least {MIN_PAIRED_EVENTS} are needed to compare models")

    def replay(kind: str, params: dict) -> BacktestResult:
        return walk_forward(frame, lambda: build_model(kind, params),
                            min_train_rows=MIN_TRAIN_ROWS, refit_rows=REFIT_ROWS,
                            start=window_start, on_progress=lambda done, total: stop())

    # 1. Replays (slow, read-only).
    active_result = replay(active.kind, active.params)
    step()
    tried: list[tuple[str, str, dict, str, Comparison | None, BacktestResult | None, str]] = []
    stamp = f"{now:%Y%m%d%H%M}"
    for kind, params in candidates_for(active):
        started = utc_now_iso()
        tag = f"{kind}-w{params['ml_weight']:.1f}" if "ml_weight" in params else kind
        label = f"{tag}-{stamp}"
        try:
            cand_result = replay(kind, params)
        except Cancelled:
            raise
        except Exception as exc:        # a failed candidate never affects the active model
            tried.append((label, kind, params, started, None, None, repr(exc)))
        else:
            comp = compare(active_result, cand_result, label)
            tried.append((label, kind, params, started, comp, cand_result, comp.reason))
        step()
    passing = [t for t in tried if t[4] is not None and t[4].promote]
    best = max(passing, key=lambda t: t[4].t_stat) if passing else None

    # 2. Record everything in one transaction.
    events = int(frame["event_id"].nunique())
    result = AssessmentResult(True, why, comparisons=[t[4] for t in tried if t[4]])
    conn.execute("BEGIN IMMEDIATE")
    try:
        dataset_id = register_dataset(conn, frame, now)
        result.dataset_label = conn.execute("SELECT label FROM dataset_versions WHERE id=?",
                                            (dataset_id,)).fetchone()[0]
        final, final_result = active, active_result
        for label, kind, params, started, comp, cand_result, log in tried:
            version = registry.register_candidate(conn, label, kind, params, dataset_id)
            if comp is None:
                outcome = "failed"
            elif best is not None and label == best[0]:
                outcome = "promoted"
            else:
                outcome = "rejected"
                if comp.promote:
                    log += "; another candidate was better"
            report = {"dataset": result.dataset_label, "dataset_events": events,
                      "active": active.label}
            if comp is not None:
                report |= {"comparison": comp.__dict__,
                           "candidate_backtest": _summary(cand_result),
                           "active_backtest": _summary(active_result)}
            conn.execute(
                "INSERT INTO training_runs(model_version_id, started_at_utc, finished_at_utc,"
                " outcome, report_json, log_text) VALUES (?,?,?,?,?,?)",
                (version.id, started, utc_now_iso(), outcome,
                 json.dumps(report, sort_keys=True, default=str), log))
            if outcome == "promoted":
                registry.promote(conn, label)
                result.promoted = label
                final, final_result = registry.get_model(conn, label), cand_result
            else:
                registry.reject(conn, label)
        performance.save_snapshot(
            conn, "backtest", performance.build_report(performance.backtest_frame(final_result)),
            model_version_id=final.id, extra={"dataset": result.dataset_label,
                                              "model": final.label})
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return result
