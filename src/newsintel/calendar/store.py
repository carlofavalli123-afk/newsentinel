"""Writing calendar data: providers, event types, events, observations and consensus.

All writes are idempotent so an interrupted sync can be repeated safely.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from newsintel.calendar.catalogue import CATALOGUE
from newsintel.timeutil import utc_now_iso

CORE_START = "2025-01-01"
EXTENDED_START = "2017-12-01"

PROVIDERS = {
    "fred": ("FRED / ALFRED (Federal Reserve Bank of St. Louis)", "https://fred.stlouisfed.org",
             "Public data; some third-party series carry their own terms"),
    "bls": ("US Bureau of Labor Statistics", "https://www.bls.gov", "Public domain"),
    "bea": ("US Bureau of Economic Analysis", "https://www.bea.gov", "Public domain"),
    "treasury": ("US Treasury (Fiscal Data, par yield curve)", "https://fiscaldata.treasury.gov",
                 "Public domain"),
    "fed": ("Board of Governors of the Federal Reserve System", "https://www.federalreserve.gov",
            "Public domain"),
    "ffexport": ("Forex Factory weekly calendar export", "https://www.forexfactory.com",
                 "Personal local use only; never redistributed"),
    "dukascopy": ("Dukascopy Bank historical datafeed", "https://www.dukascopy.com",
                  "No published licence; personal local use only; never redistributed"),
    "newsintel": ("NEWSINTEL (computed locally)", None, "Derived values"),
}


def history_tier(day: str) -> str:
    return "core" if day >= CORE_START else "extended"


def ensure_reference_data(conn: sqlite3.Connection) -> None:
    now = utc_now_iso()
    for code, (name, url, licence) in PROVIDERS.items():
        conn.execute(
            "INSERT INTO providers(code, name, homepage, licence_note, created_at_utc) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT(code) DO UPDATE SET name=excluded.name, "
            "homepage=excluded.homepage, licence_note=excluded.licence_note",
            (code, name, url, licence, now),
        )
    for e in CATALOGUE:
        conn.execute(
            "INSERT INTO event_types(code, name, category, currency, importance, unit, "
            "theory_sign, source_series, created_at_utc) VALUES (?, ?, ?, 'USD', ?, ?, ?, ?, ?) "
            "ON CONFLICT(code) DO UPDATE SET name=excluded.name, category=excluded.category, "
            "importance=excluded.importance, unit=excluded.unit, "
            "theory_sign=excluded.theory_sign, source_series=excluded.source_series",
            (e.code, e.name, e.category, e.importance, e.unit, e.theory_sign, e.fred_series, now),
        )


def provider_id(conn: sqlite3.Connection, code: str) -> int:
    row = conn.execute("SELECT id FROM providers WHERE code = ?", (code,)).fetchone()
    if row is None:
        raise KeyError(f"provider {code} not registered")
    return int(row[0])


def event_type_id(conn: sqlite3.Connection, code: str) -> int:
    row = conn.execute("SELECT id FROM event_types WHERE code = ?", (code,)).fetchone()
    if row is None:
        raise KeyError(f"event type {code} not registered")
    return int(row[0])


@dataclass(frozen=True)
class EventKey:
    type_code: str
    scheduled_date: str          # YYYY-MM-DD (US Eastern date)
    reference_period: str


def upsert_event(
    conn: sqlite3.Connection, key: EventKey, *, scheduled_at_utc: str | None,
    time_source: str, schedule_provider: str, status: str = "scheduled",
    notes: str | None = None,
) -> int:
    """Create the event or refresh its schedule. Returns the event id.

    A known time is never replaced by an unknown one.
    """
    now = utc_now_iso()
    type_id = event_type_id(conn, key.type_code)
    row = conn.execute(
        "SELECT id, scheduled_at_utc, status FROM events WHERE event_type_id=? AND "
        "scheduled_date=? AND reference_period IS ?",
        (type_id, key.scheduled_date, key.reference_period),
    ).fetchone()
    if row is None:
        # A future release stored before its reference period was known.
        row = conn.execute(
            "SELECT id, scheduled_at_utc, status FROM events WHERE event_type_id=? AND "
            "scheduled_date=? AND reference_period LIKE 'release:%'",
            (type_id, key.scheduled_date),
        ).fetchone()
        if row is not None:
            conn.execute("UPDATE events SET reference_period=? WHERE id=?",
                         (key.reference_period, row["id"]))
    prov = provider_id(conn, schedule_provider)
    if row is None:
        cur = conn.execute(
            "INSERT INTO events(event_type_id, reference_period, scheduled_at_utc, scheduled_date,"
            " time_known, status, history_tier, schedule_source_id, time_source, notes,"
            " created_at_utc, updated_at_utc) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (type_id, key.reference_period, scheduled_at_utc, key.scheduled_date,
             int(scheduled_at_utc is not None), status, history_tier(key.scheduled_date), prov,
             time_source, notes, now, now),
        )
        return int(cur.lastrowid)
    event_id = int(row["id"])
    new_time = scheduled_at_utc or row["scheduled_at_utc"]
    new_status = "released" if row["status"] == "released" else status
    conn.execute(
        "UPDATE events SET scheduled_at_utc=?, time_known=?, status=?, updated_at_utc=?,"
        " time_source=CASE WHEN ? IS NOT NULL THEN ? ELSE time_source END,"
        " notes=COALESCE(?, notes) WHERE id=?",
        (new_time, int(new_time is not None), new_status, now, scheduled_at_utc, time_source,
         notes, event_id),
    )
    return event_id


def add_observation(
    conn: sqlite3.Connection, event_id: int, kind: str, value: float | None, status: str,
    provider: str, *, vintage_date: str | None, source_ref: str | None,
    missing_reason: str | None = None,
) -> bool:
    """Insert an observation unless the same one exists. Returns True when inserted."""
    if value is None:
        status = "missing"
        missing_reason = missing_reason or "not published by the source"
    cur = conn.execute(
        "INSERT OR IGNORE INTO event_observations(event_id, kind, value, value_status,"
        " missing_reason, vintage_date, provider_id, source_ref, retrieved_at_utc)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        (event_id, kind, value, status, missing_reason if status == "missing" else None,
         vintage_date, provider_id(conn, provider), source_ref, utc_now_iso()),
    )
    return cur.rowcount > 0


def add_consensus(
    conn: sqlite3.Connection, event_id: int, value: float, value_text: str | None,
    captured_at_utc: str, provider: str, source_ref: str | None = None,
) -> bool:
    """Store a forecast captured before release. Returns False if it was already stored
    with the same value, or if the release time has already passed."""
    prov = provider_id(conn, provider)
    last = conn.execute(
        "SELECT value FROM consensus_snapshots WHERE event_id=? AND provider_id=? "
        "ORDER BY captured_at_utc DESC LIMIT 1", (event_id, prov),
    ).fetchone()
    if last is not None and last[0] == value:
        return False  # unchanged since the last capture
    scheduled = conn.execute("SELECT scheduled_at_utc FROM events WHERE id=?",
                             (event_id,)).fetchone()[0]
    if scheduled is None or captured_at_utc >= scheduled:
        return False
    conn.execute(
        "INSERT OR IGNORE INTO consensus_snapshots(event_id, value, value_text, captured_at_utc,"
        " provider_id, source_ref) VALUES (?,?,?,?,?,?)",
        (event_id, value, value_text, captured_at_utc, prov, source_ref),
    )
    return True


def mark_released(conn: sqlite3.Connection, event_id: int) -> None:
    conn.execute("UPDATE events SET status='released', updated_at_utc=? WHERE id=?",
                 (utc_now_iso(), event_id))
