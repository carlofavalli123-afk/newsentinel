"""Performance reports: how good the predictions actually were.

Two sources are reported separately and never mixed:
- ``live``: predictions stored before the release and evaluated afterwards (the real record);
- ``backtest``: the walk-forward replay of a model over the history, saved at each retraining
  assessment. It is the only evidence available until enough live predictions exist.

Every figure carries the number of observations behind it. Snapshots are append-only, so the
trend over time can always be reconstructed.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict

import pandas as pd

from newsintel.learning.evaluation import METHOD as EVAL_METHOD
from newsintel.predict.engine import HorizonPerformance
from newsintel.stats.metrics import CLASSES, MetricsReport, evaluate
from newsintel.timeutil import utc_now_iso

MIN_LIVE_FOR_CONFIDENCE = 30     # live evaluations per horizon before they replace the backtest
MIN_FOR_SKILL = 20

_LIVE = """
SELECT ev.prediction_id, ev.horizon_minutes AS horizon, ev.actual_direction AS outcome,
       ev.hit, ev.move_usd, ev.evaluated_at_utc,
       ph.status, ph.p_long, ph.p_short, ph.p_neutral, ph.confidence,
       p.model_version_id, m.label AS model_label, e.scheduled_at_utc AS release_utc,
       t.code AS type_code,
       (SELECT r.pre_atr_1h FROM event_reactions r WHERE r.event_id = e.id
          AND r.horizon_minutes = ev.horizon_minutes AND r.status = 'ok' LIMIT 1) AS pre_atr_1h
FROM evaluations ev
JOIN prediction_horizons ph ON ph.prediction_id = ev.prediction_id
     AND ph.horizon_minutes = ev.horizon_minutes
JOIN predictions p ON p.id = ev.prediction_id
JOIN model_versions m ON m.id = p.model_version_id
JOIN events e ON e.id = p.event_id
JOIN event_types t ON t.id = e.event_type_id
WHERE ev.method_version = ?
ORDER BY e.scheduled_at_utc, ev.horizon_minutes
"""

_COLUMNS = ["prediction_id", "horizon", "outcome", "hit", "move_usd", "evaluated_at_utc",
            "status", "p_long", "p_short", "p_neutral", "confidence", "model_version_id",
            "model_label", "release_utc", "type_code", "pre_atr_1h"]


def live_frame(conn: sqlite3.Connection) -> pd.DataFrame:
    """Every evaluated prediction horizon, insufficient-data ones included."""
    rows = conn.execute(_LIVE, (EVAL_METHOD,)).fetchall()
    frame = pd.DataFrame([tuple(r) for r in rows], columns=_COLUMNS)
    frame["release_utc"] = pd.to_datetime(frame["release_utc"], utc=True)
    return frame


def volatility_regime(atr: pd.Series) -> pd.Series:
    """Low / normal / high by terciles of the pre-release 1h ATR within the report."""
    out = pd.Series("unknown", index=atr.index, dtype=object)
    known = atr.dropna()
    if len(known) >= 3:
        lo, hi = known.quantile([1 / 3, 2 / 3])
        out[atr.notna() & (atr <= lo)] = "low"
        out[atr.notna() & (atr > lo) & (atr <= hi)] = "normal"
        out[atr.notna() & (atr > hi)] = "high"
    return out


def _metrics(group: pd.DataFrame) -> dict:
    ok = group[group["status"] == "ok"]
    probs = [{"LONG": r.p_long, "SHORT": r.p_short, "NEUTRAL": r.p_neutral}
             for r in ok.itertuples(index=False)]
    report: MetricsReport = evaluate(probs, list(ok["outcome"]))
    out = {
        "n": report.n,
        "insufficient_data": int((group["status"] != "ok").sum()),
        "accuracy": report.accuracy,
        "directional_accuracy": report.directional_accuracy,
        "directional_n": report.directional_n,
        "brier": report.brier,
        "brier_skill": brier_skill(probs, list(ok["outcome"])),
        "log_loss": report.log_loss,
        "macro_f1": report.macro_f1,
        "calibration_error": report.calibration_error,
        "calibration": [asdict(b) for b in report.calibration],
        "per_class": {c: asdict(s) for c, s in report.per_class.items()},
    }
    if report.n:
        conf = ok["confidence"].dropna()
        out["mean_confidence"] = float(conf.mean()) if len(conf) else None
    return out


def brier_skill(probs: list[dict[str, float]], outcomes: list[str]) -> float | None:
    """1 - Brier / Brier of always forecasting the observed base rates (None if too few)."""
    n = len(outcomes)
    if n < MIN_FOR_SKILL:
        return None
    base = {c: sum(o == c for o in outcomes) / n for c in CLASSES}
    ref = sum(sum((base[c] - (o == c)) ** 2 for c in CLASSES) for o in outcomes) / n
    if ref == 0:
        return None
    model = sum(sum((p[c] - (o == c)) ** 2 for c in CLASSES)
                for p, o in zip(probs, outcomes, strict=True)) / n
    return 1 - model / ref


def _grouped(frame: pd.DataFrame, key: str | pd.Series) -> dict:
    if frame.empty:
        return {}
    return {str(k): _metrics(g) for k, g in frame.groupby(key, sort=True)}


def build_report(frame: pd.DataFrame) -> dict:
    """Overall, by horizon, event type, model version, volatility regime and month."""
    frame = frame.copy()
    if frame.empty:
        return {"overall": _metrics(frame), "by_horizon": {}, "by_event_type": {},
                "by_model": {}, "by_volatility": {}, "by_month": {}}
    frame["volatility"] = volatility_regime(frame["pre_atr_1h"])
    frame["month"] = frame["release_utc"].dt.strftime("%Y-%m")
    return {
        "overall": _metrics(frame),
        "by_horizon": _grouped(frame, "horizon"),
        "by_event_type": _grouped(frame, "type_code"),
        "by_model": _grouped(frame, "model_label"),
        "by_volatility": _grouped(frame, "volatility"),
        "by_month": _grouped(frame, "month"),
    }


def backtest_frame(result) -> pd.DataFrame:
    """A walk-forward ``BacktestResult`` in the same shape as :func:`live_frame`."""
    rows = []
    for r in result.rows:
        p = r.probabilities or {}
        rows.append({"prediction_id": None, "horizon": r.horizon, "outcome": r.outcome,
                     "hit": None, "move_usd": None, "evaluated_at_utc": None,
                     "status": "ok" if r.probabilities else "insufficient_data",
                     "p_long": p.get("LONG"), "p_short": p.get("SHORT"),
                     "p_neutral": p.get("NEUTRAL"), "confidence": None,
                     "model_version_id": None, "model_label": result.model,
                     "release_utc": r.release_utc, "type_code": r.type_code,
                     "pre_atr_1h": getattr(r, "pre_atr_1h", None)})
    frame = pd.DataFrame(rows, columns=_COLUMNS)
    frame["release_utc"] = pd.to_datetime(frame["release_utc"], utc=True)
    return frame


def save_snapshot(conn: sqlite3.Connection, scope: str, report: dict,
                  model_version_id: int | None = None, extra: dict | None = None) -> int:
    if scope not in ("live", "backtest"):
        raise ValueError(scope)
    payload = dict(report, **(extra or {}))
    cur = conn.execute(
        "INSERT INTO performance_snapshots(created_at_utc, scope, model_version_id, report_json)"
        " VALUES (?,?,?,?)",
        (utc_now_iso(), scope, model_version_id, json.dumps(payload, sort_keys=True,
                                                            default=str)))
    return cur.lastrowid


def latest_snapshot(conn: sqlite3.Connection, scope: str,
                    model_version_id: int | None = None) -> dict | None:
    sql = "SELECT report_json FROM performance_snapshots WHERE scope=?"
    args: list = [scope]
    if model_version_id is not None:
        sql += " AND model_version_id=?"
        args.append(model_version_id)
    r = conn.execute(sql + " ORDER BY id DESC LIMIT 1", args).fetchone()
    return json.loads(r[0]) if r else None


def snapshot_history(conn: sqlite3.Connection, scope: str = "live") -> list[tuple[str, dict]]:
    return [(r[0], json.loads(r[1])) for r in conn.execute(
        "SELECT created_at_utc, report_json FROM performance_snapshots WHERE scope=? "
        "ORDER BY id", (scope,))]


def refresh_live_snapshot(conn: sqlite3.Connection) -> dict:
    """Recompute the live report; store a snapshot only when new evaluations arrived."""
    frame = live_frame(conn)
    report = build_report(frame)
    count = len(frame)
    previous = latest_snapshot(conn, "live")
    if count and (previous is None or previous.get("evaluations") != count):
        save_snapshot(conn, "live", report, extra={"evaluations": count})
    report["evaluations"] = count
    return report


def horizon_performance(conn: sqlite3.Connection,
                        model_version_id: int | None = None) -> dict[int, HorizonPerformance]:
    """Calibration and skill per horizon for the confidence score.

    Live evaluations are used once a horizon has ``MIN_LIVE_FOR_CONFIDENCE`` of them;
    otherwise the latest walk-forward backtest of the given model version; otherwise nothing
    (the confidence score then treats calibration and skill as unknown).
    """
    out: dict[int, HorizonPerformance] = {}
    live = latest_snapshot(conn, "live") or {}
    backtest = latest_snapshot(conn, "backtest", model_version_id) or {}
    for source in (backtest, live):        # live overrides backtest where it is large enough
        for h, m in (source.get("by_horizon") or {}).items():
            if source is live and (m.get("n") or 0) < MIN_LIVE_FOR_CONFIDENCE:
                continue
            if not m.get("n"):
                continue
            out[int(h)] = HorizonPerformance(m.get("calibration_error"), m.get("brier_skill"))
    return out
