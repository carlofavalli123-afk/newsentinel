"""Read-only queries behind the interface. Plain SQLite, testable without Qt."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta

from newsintel.timeutil import to_utc_iso

_EVENT_COLUMNS = """
e.id, e.scheduled_at_utc, e.scheduled_date, e.time_known, e.status, e.history_tier,
e.reference_period, e.time_source, t.code, t.name, t.category, t.importance, t.currency,
t.unit, p.name AS source,
(SELECT o.value FROM event_observations o WHERE o.event_id=e.id AND o.kind='previous'
   AND o.value IS NOT NULL ORDER BY o.vintage_date LIMIT 1) AS previous,
(SELECT c.value FROM consensus_snapshots c WHERE c.event_id=e.id
   AND (e.scheduled_at_utc IS NULL OR c.captured_at_utc < e.scheduled_at_utc)
   ORDER BY c.captured_at_utc DESC LIMIT 1) AS consensus,
(SELECT o.value FROM event_observations o WHERE o.event_id=e.id AND o.kind='actual'
   AND o.value IS NOT NULL ORDER BY o.vintage_date LIMIT 1) AS actual,
(SELECT o.value_status FROM event_observations o WHERE o.event_id=e.id AND o.kind='actual'
   AND o.value IS NOT NULL ORDER BY o.vintage_date LIMIT 1) AS actual_status,
(SELECT COUNT(*) FROM event_observations o WHERE o.event_id=e.id AND o.kind='actual'
   AND o.value_status='revised') AS revisions
"""


def calendar(conn: sqlite3.Connection, start: str, end: str,
             importance: set[str] | None = None, category: str | None = None,
             limit: int = 2000) -> list[sqlite3.Row]:
    """Events whose release date lies in [start, end) (YYYY-MM-DD, US Eastern dates)."""
    sql = (f"SELECT {_EVENT_COLUMNS} FROM events e JOIN event_types t ON t.id=e.event_type_id "
           "LEFT JOIN providers p ON p.id=e.schedule_source_id "
           "WHERE e.scheduled_date >= ? AND e.scheduled_date < ?")
    args: list = [start, end]
    if importance:
        sql += f" AND t.importance IN ({','.join('?' * len(importance))})"
        args += sorted(importance)
    if category:
        sql += " AND t.category = ?"
        args.append(category)
    sql += " ORDER BY e.scheduled_date, e.scheduled_at_utc LIMIT ?"
    args.append(limit)
    return conn.execute(sql, args).fetchall()


def upcoming(conn: sqlite3.Connection, now: datetime, days: int = 7) -> list[sqlite3.Row]:
    return conn.execute(
        f"SELECT {_EVENT_COLUMNS} FROM events e JOIN event_types t ON t.id=e.event_type_id "
        "LEFT JOIN providers p ON p.id=e.schedule_source_id WHERE e.status='scheduled' "
        "AND e.scheduled_at_utc > ? AND e.scheduled_at_utc <= ? ORDER BY e.scheduled_at_utc",
        (to_utc_iso(now), to_utc_iso(now + timedelta(days=days)))).fetchall()


def categories(conn: sqlite3.Connection) -> list[str]:
    return [r[0] for r in conn.execute("SELECT DISTINCT category FROM event_types ORDER BY 1")]


def event_types(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT code, name, category, importance, theory_sign FROM event_types "
                        "ORDER BY category, name").fetchall()


# ---------------------------------------------------------------- predictions
def horizons(conn: sqlite3.Connection, prediction_id: int) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM prediction_horizons WHERE prediction_id=? "
                        "ORDER BY horizon_minutes", (prediction_id,)).fetchall()


def latest_predictions(conn: sqlite3.Connection, now: datetime,
                       days: int = 7) -> list[sqlite3.Row]:
    """The latest prediction of each upcoming event, with its 1-hour horizon."""
    return conn.execute(
        "SELECT p.id, p.event_id, p.generated_at_utc, p.data_quality, m.label AS model,"
        " e.scheduled_at_utc, t.name, t.code, t.importance, h.status, h.direction, h.p_long,"
        " h.p_short, h.p_neutral, h.confidence, h.sample_size, h.insufficient_reason"
        " FROM predictions p JOIN events e ON e.id=p.event_id"
        " JOIN event_types t ON t.id=e.event_type_id JOIN model_versions m"
        " ON m.id=p.model_version_id LEFT JOIN prediction_horizons h ON h.prediction_id=p.id"
        " AND h.horizon_minutes=60 WHERE e.scheduled_at_utc > ? AND e.scheduled_at_utc <= ?"
        " AND p.id = (SELECT q.id FROM predictions q WHERE q.event_id=p.event_id"
        "             ORDER BY q.generated_at_utc DESC, q.id DESC LIMIT 1)"
        " ORDER BY e.scheduled_at_utc",
        (to_utc_iso(now), to_utc_iso(now + timedelta(days=days)))).fetchall()


def prediction(conn: sqlite3.Connection, prediction_id: int) -> dict | None:
    row = conn.execute(
        "SELECT p.*, m.label AS model, m.kind AS model_kind, e.scheduled_at_utc, e.status AS"
        " event_status, t.name, t.code, t.importance, t.category FROM predictions p"
        " JOIN events e ON e.id=p.event_id JOIN event_types t ON t.id=e.event_type_id"
        " JOIN model_versions m ON m.id=p.model_version_id WHERE p.id=?",
        (prediction_id,)).fetchone()
    if row is None:
        return None
    out = dict(row)
    out["context"] = json.loads(row["context_json"])
    out["explanation"] = json.loads(row["explanation_json"])
    out["horizons"] = [dict(h) for h in horizons(conn, prediction_id)]
    out["evaluations"] = [dict(e) for e in conn.execute(
        "SELECT * FROM evaluations WHERE prediction_id=? ORDER BY horizon_minutes",
        (prediction_id,))]
    out["versions"] = conn.execute("SELECT COUNT(*) FROM predictions WHERE event_id=?",
                                   (row["event_id"],)).fetchone()[0]
    return out


def prediction_history(conn: sqlite3.Connection, start: str | None = None,
                       end: str | None = None, type_code: str | None = None,
                       limit: int = 5000) -> list[sqlite3.Row]:
    sql = ("SELECT p.id, p.generated_at_utc, p.data_quality, m.label AS model,"
           " e.scheduled_at_utc, t.name, t.code, h.status, h.direction, h.p_long, h.p_short,"
           " h.p_neutral, h.confidence,"
           " (SELECT COUNT(*) FROM evaluations v WHERE v.prediction_id=p.id) AS evaluated,"
           " (SELECT SUM(v.hit) FROM evaluations v WHERE v.prediction_id=p.id) AS hits,"
           " (SELECT COUNT(v.hit) FROM evaluations v WHERE v.prediction_id=p.id) AS scored"
           " FROM predictions p JOIN events e ON e.id=p.event_id"
           " JOIN event_types t ON t.id=e.event_type_id"
           " JOIN model_versions m ON m.id=p.model_version_id"
           " LEFT JOIN prediction_horizons h ON h.prediction_id=p.id AND h.horizon_minutes=60"
           " WHERE 1=1")
    args: list = []
    if start:
        sql += " AND p.generated_at_utc >= ?"
        args.append(start)
    if end:
        sql += " AND p.generated_at_utc < ?"
        args.append(end)
    if type_code:
        sql += " AND t.code = ?"
        args.append(type_code)
    sql += " ORDER BY p.generated_at_utc DESC, p.id DESC LIMIT ?"
    args.append(limit)
    return conn.execute(sql, args).fetchall()


# ---------------------------------------------------------------- status and learning
def sync_status(conn: sqlite3.Connection) -> dict:
    last_ok = conn.execute("SELECT MAX(finished_at_utc) FROM sync_runs WHERE status IN "
                           "('completed','partial')").fetchone()[0]
    last = conn.execute("SELECT * FROM sync_runs WHERE finished_at_utc IS NOT NULL "
                        "ORDER BY id DESC LIMIT 1").fetchone()
    failed = []
    if last is not None:
        failed = [dict(r) for r in conn.execute(
            "SELECT unit, detail FROM sync_unit_results WHERE sync_run_id=? AND status='failed'",
            (last["id"],))]
    return {"last_success": last_ok, "last_run": dict(last) if last else None,
            "failed": failed}


def source_status(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT p.code, p.name, c.dataset, c.covered_until_utc, c.last_success_utc, c.last_error"
        " FROM sync_checkpoints c JOIN providers p ON p.id=c.provider_id"
        " ORDER BY p.code, c.dataset").fetchall()


def learning_status(conn: sqlite3.Connection) -> dict:
    active = conn.execute(
        "SELECT m.*, d.label AS dataset_label, d.data_cutoff_utc, d.row_count FROM model_versions"
        " m LEFT JOIN dataset_versions d ON d.id=m.dataset_version_id WHERE m.status='active'"
    ).fetchone()
    latest_dataset = conn.execute("SELECT * FROM dataset_versions ORDER BY id DESC LIMIT 1"
                                  ).fetchone()
    return {
        "active": dict(active) if active else None,
        "latest_dataset": dict(latest_dataset) if latest_dataset else None,
        "last_evaluation": conn.execute("SELECT MAX(evaluated_at_utc) FROM evaluations"
                                        ).fetchone()[0],
        "evaluated_predictions": conn.execute(
            "SELECT COUNT(DISTINCT prediction_id) FROM evaluations").fetchone()[0],
        "evaluated_horizons": conn.execute("SELECT COUNT(*) FROM evaluations").fetchone()[0],
        "predictions": conn.execute("SELECT COUNT(*) FROM predictions").fetchone()[0],
        "measured_events": conn.execute(
            "SELECT COUNT(DISTINCT event_id) FROM event_reactions WHERE status='ok'"
        ).fetchone()[0],
    }


def training_runs(conn: sqlite3.Connection, limit: int = 200) -> list[dict]:
    out = []
    for r in conn.execute(
            "SELECT r.*, m.label, m.kind FROM training_runs r JOIN model_versions m"
            " ON m.id=r.model_version_id ORDER BY r.id DESC LIMIT ?", (limit,)):
        d = dict(r)
        d["report"] = json.loads(r["report_json"] or "{}")
        out.append(d)
    return out


def models(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT m.id, m.label, m.kind, m.status, m.params_json, m.created_at_utc,"
        " d.label AS dataset, (SELECT COUNT(*) FROM predictions p WHERE"
        " p.model_version_id=m.id) AS predictions FROM model_versions m LEFT JOIN"
        " dataset_versions d ON d.id=m.dataset_version_id ORDER BY m.id DESC").fetchall()


def notifications(conn: sqlite3.Connection, limit: int = 500) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM notifications ORDER BY id DESC LIMIT ?",
                        (limit,)).fetchall()


def unread_notifications(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM notifications WHERE read_at_utc IS NULL"
                        ).fetchone()[0]


def price_series(conn: sqlite3.Connection, instrument: int, start: datetime,
                 cutoff: datetime) -> list[tuple[str, float]]:
    """Hourly closes (last 1-minute close of each hour) between ``start`` and ``cutoff``."""
    return [(r[0], r[1]) for r in conn.execute(
        "SELECT substr(open_time_utc, 1, 13) AS h, close, MAX(open_time_utc) FROM price_bars"
        " WHERE instrument_id=? AND timeframe='1m' AND open_time_utc>=? AND open_time_utc<?"
        " GROUP BY h ORDER BY h", (instrument, to_utc_iso(start), to_utc_iso(cutoff)))]
