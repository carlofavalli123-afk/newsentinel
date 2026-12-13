"""Which notifications are due. Pure database logic, no user interface.

:func:`collect` is called by the running application (every 30 seconds and after each
synchronisation). Every notification has a stable key; a key that already exists is never
inserted or shown again. Nothing here runs when NEWSINTEL is closed.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta

from newsintel.timeutil import parse_utc_iso, to_utc_iso, utc_now_iso

DEFAULT_ALERT_MINUTES = (30, 15, 5)
ACTUAL_WINDOW = timedelta(hours=24)      # older releases (history imports) are not announced
RECENT_WINDOW = timedelta(days=7)
PERFORMANCE_CHANGE = 0.05                # accuracy change worth announcing
MIN_PERFORMANCE_N = 30


@dataclass(frozen=True)
class Notification:
    key: str
    kind: str
    title: str
    body: str
    event_id: int | None = None


def local_time(iso: str) -> str:
    return parse_utc_iso(iso).astimezone().strftime("%a %d %b %H:%M")


def _prediction_line(conn: sqlite3.Connection, event_id: int) -> str:
    p = conn.execute("SELECT id FROM predictions WHERE event_id=? ORDER BY generated_at_utc DESC,"
                     " id DESC LIMIT 1", (event_id,)).fetchone()
    if p is None:
        return "No prediction available."
    h = conn.execute("SELECT * FROM prediction_horizons WHERE prediction_id=? AND "
                     "horizon_minutes=60", (p["id"],)).fetchone()
    if h is None or h["status"] != "ok":
        return "1h prediction: INSUFFICIENT DATA."
    return (f"1h prediction: {h['direction']} (LONG {h['p_long']:.0%}, SHORT {h['p_short']:.0%},"
            f" NEUTRAL {h['p_neutral']:.0%}), confidence {h['confidence']:.0f}/100.")


def upcoming_alerts(conn: sqlite3.Connection, now: datetime,
                    minutes: tuple[int, ...] = DEFAULT_ALERT_MINUTES) -> list[Notification]:
    out = []
    if not minutes:
        return out
    horizon = to_utc_iso(now + timedelta(minutes=max(minutes)))
    rows = conn.execute(
        "SELECT e.id, e.scheduled_at_utc, t.name, t.importance FROM events e JOIN event_types t"
        " ON t.id=e.event_type_id WHERE e.status='scheduled' AND e.time_known=1"
        " AND e.scheduled_at_utc > ? AND e.scheduled_at_utc <= ? AND t.importance IN"
        " ('high','medium') ORDER BY e.scheduled_at_utc", (to_utc_iso(now), horizon)).fetchall()
    for r in rows:
        left = (parse_utc_iso(r["scheduled_at_utc"]) - now).total_seconds() / 60
        due = [m for m in sorted(minutes) if left <= m]
        if not due:
            continue
        m = due[0]          # the closest threshold only: no burst of three alerts at once
        out.append(Notification(
            f"alert:{m}:{r['id']}", "event_alert", f"{r['name']} in {m} minutes",
            f"Importance: {r['importance']}. Scheduled {local_time(r['scheduled_at_utc'])}. "
            + _prediction_line(conn, r["id"]), r["id"]))
    return out


def prediction_notes(conn: sqlite3.Connection, now: datetime) -> list[Notification]:
    out = []
    rows = conn.execute(
        "SELECT p.id, p.event_id, t.name, e.scheduled_at_utc, (SELECT COUNT(*) FROM predictions q"
        " WHERE q.event_id=p.event_id AND q.id < p.id) AS earlier FROM predictions p"
        " JOIN events e ON e.id=p.event_id JOIN event_types t ON t.id=e.event_type_id"
        " WHERE e.scheduled_at_utc > ? ORDER BY p.id", (to_utc_iso(now),)).fetchall()
    for r in rows:
        changed = r["earlier"] > 0
        out.append(Notification(
            f"prediction:{r['id']}", "prediction_changed" if changed else "prediction_new",
            f"{'Prediction changed' if changed else 'New prediction'}: {r['name']}",
            f"Release {local_time(r['scheduled_at_utc'])}. "
            + _prediction_line(conn, r["event_id"]), r["event_id"]))
    return out


def actual_notes(conn: sqlite3.Connection, now: datetime) -> list[Notification]:
    rows = conn.execute(
        "SELECT o.id, o.value, o.value_status, e.id AS event_id, e.scheduled_at_utc, t.name,"
        " t.unit FROM event_observations o JOIN events e ON e.id=o.event_id JOIN event_types t"
        " ON t.id=e.event_type_id WHERE o.kind='actual' AND o.value IS NOT NULL"
        " AND e.scheduled_at_utc > ? AND e.scheduled_at_utc <= ? ORDER BY o.id",
        (to_utc_iso(now - ACTUAL_WINDOW), to_utc_iso(now))).fetchall()
    return [Notification(f"actual:{r['id']}", "actual",
                         f"New data: {r['name']}",
                         f"Actual {r['value']:g} {r['unit'] or ''} ({r['value_status']}).",
                         r["event_id"]) for r in rows]


def evaluation_note(conn: sqlite3.Connection) -> list[Notification]:
    row = conn.execute("SELECT MAX(id), COUNT(DISTINCT prediction_id) FROM evaluations").fetchone()
    if not row[0]:
        return []
    last = conn.execute("SELECT dedupe_key FROM notifications WHERE kind='evaluation' "
                        "ORDER BY id DESC LIMIT 1").fetchone()
    previous_max = int(last[0].split(":")[1]) if last else 0
    new = conn.execute(
        "SELECT COUNT(*), SUM(hit), COUNT(hit) FROM evaluations WHERE id > ?",
        (previous_max,)).fetchone()
    if not new[0]:
        return []
    scored = (f"{new[1] or 0} of {new[2]} scored horizons correct" if new[2]
              else "no scored horizons")
    return [Notification(f"evaluation:{row[0]}", "evaluation",
                         "Previous predictions evaluated",
                         f"{new[0]} prediction horizons evaluated ({scored}).")]


def model_notes(conn: sqlite3.Connection, now: datetime) -> list[Notification]:
    rows = conn.execute(
        "SELECT r.id, m.label, r.log_text FROM training_runs r JOIN model_versions m"
        " ON m.id=r.model_version_id WHERE r.outcome='promoted' AND r.finished_at_utc >= ?",
        (to_utc_iso(now - RECENT_WINDOW),)).fetchall()
    return [Notification(f"model:{r['id']}", "model_promoted", "New model validated",
                         f"{r['label']} is now the active model: {r['log_text']}.")
            for r in rows]


def performance_note(conn: sqlite3.Connection) -> list[Notification]:
    rows = conn.execute("SELECT id, report_json FROM performance_snapshots WHERE scope='live'"
                        " ORDER BY id DESC LIMIT 2").fetchall()
    if len(rows) < 2:
        return []
    new, old = (json.loads(r["report_json"])["overall"] for r in rows)
    if min(new.get("n") or 0, old.get("n") or 0) < MIN_PERFORMANCE_N:
        return []
    if new.get("accuracy") is None or old.get("accuracy") is None:
        return []
    delta = new["accuracy"] - old["accuracy"]
    if abs(delta) < PERFORMANCE_CHANGE:
        return []
    word = "improved" if delta > 0 else "deteriorated"
    return [Notification(f"performance:{rows[0]['id']}", "performance",
                         f"Model performance {word}",
                         f"Live accuracy {old['accuracy']:.0%} -> {new['accuracy']:.0%} "
                         f"over {new['n']} evaluated forecasts.")]


def sync_failure_notes(conn: sqlite3.Connection) -> list[Notification]:
    run = conn.execute("SELECT id FROM sync_runs WHERE finished_at_utc IS NOT NULL "
                       "ORDER BY id DESC LIMIT 1").fetchone()
    if run is None:
        return []
    rows = conn.execute("SELECT id, unit, detail FROM sync_unit_results WHERE sync_run_id=? AND"
                        " status='failed'", (run["id"],)).fetchall()
    return [Notification(f"syncfail:{r['id']}", "sync_failed", f"Update failed: {r['unit']}",
                         (r["detail"] or "").splitlines()[0][:300] if r["detail"] else "")
            for r in rows]


def collect(conn: sqlite3.Connection, now: datetime,
            alert_minutes: tuple[int, ...] = DEFAULT_ALERT_MINUTES) -> list[Notification]:
    """Store and return the notifications that are new since the last call."""
    candidates = (upcoming_alerts(conn, now, alert_minutes) + prediction_notes(conn, now)
                  + actual_notes(conn, now) + evaluation_note(conn) + model_notes(conn, now)
                  + performance_note(conn) + sync_failure_notes(conn))
    fresh = []
    created = utc_now_iso()
    for n in candidates:
        cur = conn.execute(
            "INSERT OR IGNORE INTO notifications(kind, title, body, event_id, created_at_utc,"
            " dedupe_key) VALUES (?,?,?,?,?,?)",
            (n.kind, n.title, n.body, n.event_id, created, n.key))
        if cur.rowcount:
            fresh.append(n)
    return fresh


def mark_all_read(conn: sqlite3.Connection) -> None:
    conn.execute("UPDATE notifications SET read_at_utc=? WHERE read_at_utc IS NULL",
                 (utc_now_iso(),))
