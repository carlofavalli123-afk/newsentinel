"""Importers that turn provider data into calendar events and observations."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from newsintel.calendar import store
from newsintel.calendar.catalogue import (
    AUCTION_TERMS,
    BY_CODE,
    CATALOGUE,
    EventDef,
    by_export_title,
)
from newsintel.calendar.derive import EASTERN, derive_releases
from newsintel.providers.fed import FedClient
from newsintel.providers.ffexport import WeeklyExportClient
from newsintel.providers.fred import FredClient, VintageObservation
from newsintel.providers.treasury import TreasuryClient
from newsintel.timeutil import to_utc_iso, utc_now_iso


@dataclass
class ImportStats:
    events: int = 0
    observations: int = 0
    consensus: int = 0

    def __str__(self) -> str:
        parts = [f"{self.events} events", f"{self.observations} values"]
        if self.consensus:
            parts.append(f"{self.consensus} forecasts")
        return ", ".join(parts)


def _released(scheduled_at_utc: str | None, release_date: str, now_iso: str) -> bool:
    if scheduled_at_utc:
        return scheduled_at_utc <= now_iso
    return release_date < now_iso[:10]


def economic_series_defs() -> dict[str, list[EventDef]]:
    """Event definitions grouped by FRED series (several headlines share one series)."""
    grouped: dict[str, list[EventDef]] = {}
    for e in CATALOGUE:
        if e.fred_series and e.code != "US_FOMC_RATE":
            grouped.setdefault(e.fred_series, []).append(e)
    return grouped


def import_economic_series(
    conn: sqlite3.Connection, fred: FredClient, series_id: str, defs: list[EventDef],
    since: str,
) -> ImportStats:
    """Import released values (with vintages) and scheduled future releases for one series."""
    # Fetch one extra year so y/y and m/m headlines of the first period can be computed.
    fetch_from = date.fromisoformat(since) - timedelta(days=430)
    vintages: list[VintageObservation] = fred.vintages(series_id, start=fetch_from)
    future = [d.date for d in fred.release_dates(fred.series_release_id(series_id),
                                                  start=datetime.now(UTC).date())]
    stats = ImportStats()
    now = utc_now_iso()
    conn.execute("BEGIN IMMEDIATE")
    try:
        for defn in defs:
            for rec in derive_releases(defn, vintages, since):
                event_id = store.upsert_event(
                    conn, store.EventKey(defn.code, rec.release_date, rec.period),
                    scheduled_at_utc=rec.scheduled_at_utc, time_source=rec.time_source,
                    schedule_provider="fred",
                )
                stats.events += 1
                ref = f"ALFRED {series_id} {rec.period}"
                stats.observations += store.add_observation(
                    conn, event_id, "actual", rec.actual, "preliminary", "fred",
                    vintage_date=rec.release_date, source_ref=ref)
                stats.observations += store.add_observation(
                    conn, event_id, "previous", rec.previous, "revised", "fred",
                    vintage_date=rec.release_date, source_ref=ref)
                for rev in rec.revisions:
                    stats.observations += store.add_observation(
                        conn, event_id, "actual", rev.value, "revised", "fred",
                        vintage_date=rev.vintage_date, source_ref=ref)
                if _released(rec.scheduled_at_utc, rec.release_date, now):
                    store.mark_released(conn, event_id)
            for day in future:
                when = _at_eastern(day, defn.release_time_et)
                store.upsert_event(
                    conn, store.EventKey(defn.code, day, f"release:{day}"),
                    scheduled_at_utc=when, schedule_provider="fred",
                    time_source="FRED release calendar + agency standard release time (ET)",
                )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return stats


def import_fomc(conn: sqlite3.Connection, fred: FredClient, since: str) -> ImportStats:
    """FOMC decisions: dates from FRED's release calendar, the decided upper bound from the
    target-rate series (value effective the day after the announcement)."""
    defn = BY_CODE["US_FOMC_RATE"]
    release_id = fred.series_release_id(defn.fred_series)
    dates = [d.date for d in fred.release_dates(release_id) if d.date >= since]
    start = date.fromisoformat(since) - timedelta(days=10)
    levels = {o.date: o.value for o in fred.observations(defn.fred_series, start=start)}
    stats = ImportStats()
    now = utc_now_iso()
    conn.execute("BEGIN IMMEDIATE")
    try:
        for day in dates:
            when = _at_eastern(day, defn.release_time_et)
            event_id = store.upsert_event(
                conn, store.EventKey(defn.code, day, f"FOMC {day}"), scheduled_at_utc=when,
                time_source="FRED release calendar + 14:00 ET statement time",
                schedule_provider="fred")
            stats.events += 1
            after = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
            if when <= now and after in levels:
                stats.observations += store.add_observation(
                    conn, event_id, "actual", levels[after], "final", "fred",
                    vintage_date=after, source_ref=f"FRED {defn.fred_series} {after}")
                stats.observations += store.add_observation(
                    conn, event_id, "previous", levels.get(day), "final", "fred",
                    vintage_date=day, source_ref=f"FRED {defn.fred_series} {day}")
                store.mark_released(conn, event_id)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return stats


def import_auctions(conn: sqlite3.Connection, treasury: TreasuryClient, since: str) -> ImportStats:
    stats = ImportStats()
    auctions = treasury.auctions(date.fromisoformat(since)) + treasury.upcoming_auctions()
    now = utc_now_iso()
    conn.execute("BEGIN IMMEDIATE")
    try:
        for a in auctions:
            code = AUCTION_TERMS.get(a.security_term)
            if code is None or a.security_type not in ("Note", "Bond"):
                continue
            defn = BY_CODE[code]
            when = _at_eastern(a.auction_date, defn.release_time_et)
            event_id = store.upsert_event(
                conn, store.EventKey(code, a.auction_date, a.cusip or f"release:{a.auction_date}"),
                scheduled_at_utc=when, time_source="Treasury auction date + 13:00 ET close",
                schedule_provider="treasury")
            stats.events += 1
            if not a.scheduled_only and when <= now:
                stats.observations += store.add_observation(
                    conn, event_id, "actual", a.high_yield, "final", "treasury",
                    vintage_date=a.auction_date, source_ref=f"auction high yield {a.cusip}")
                store.mark_released(conn, event_id)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return stats


def import_fed_feeds(conn: sqlite3.Connection, fed: FedClient) -> ImportStats:
    """Speeches and FOMC minutes from the Fed's RSS feeds (recent items only)."""
    stats = ImportStats()
    items = fed.feed("speeches") + fed.feed("monetary_policy")
    now = utc_now_iso()
    conn.execute("BEGIN IMMEDIATE")
    try:
        for item in items:
            if item.published_utc is None:
                continue
            title = item.title.lower()
            if item.feed == "monetary_policy":
                if "minutes of the federal open market committee" not in title:
                    continue
                code = "US_FOMC_MINUTES"
            else:
                code = "US_FED_CHAIR_SPEECH" if "powell" in title else "US_FED_SPEECH"
            published = datetime.strptime(item.published_utc, "%Y-%m-%dT%H:%M:%SZ")
            day_et = published.replace(tzinfo=UTC).astimezone(EASTERN).date().isoformat()
            event_id = store.upsert_event(
                conn, store.EventKey(code, day_et, item.link), scheduled_at_utc=item.published_utc,
                time_source="publication time on federalreserve.gov",
                schedule_provider="fed", notes=item.title)
            stats.events += 1
            if item.published_utc <= now:
                store.mark_released(conn, event_id)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return stats


def capture_weekly_consensus(conn: sqlite3.Connection, client: WeeklyExportClient) -> ImportStats:
    """Store this week's forecasts for events that have not been released yet."""
    stats = ImportStats()
    captured_at = utc_now_iso()
    events = client.this_week("USD")
    conn.execute("BEGIN IMMEDIATE")
    try:
        for ev in events:
            defn = by_export_title(ev.title)
            if defn is None or ev.scheduled_utc is None:
                continue
            when = datetime.strptime(ev.scheduled_utc, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
            day_et = when.astimezone(EASTERN).date().isoformat()
            event_id = _find_event(conn, defn.code, day_et)
            if event_id is None:
                event_id = store.upsert_event(
                    conn, store.EventKey(defn.code, day_et, f"release:{day_et}"),
                    scheduled_at_utc=ev.scheduled_utc,
                    time_source="weekly calendar export", schedule_provider="ffexport")
                stats.events += 1
            if ev.forecast is not None and captured_at < ev.scheduled_utc:
                value = round(ev.forecast * defn.export_factor, 6)
                stats.consensus += store.add_consensus(
                    conn, event_id, value, ev.forecast_text, captured_at, "ffexport",
                    source_ref=ev.title)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return stats


def _find_event(conn: sqlite3.Connection, code: str, day: str) -> int | None:
    row = conn.execute(
        "SELECT e.id FROM events e JOIN event_types t ON t.id = e.event_type_id "
        "WHERE t.code=? AND e.scheduled_date=? ORDER BY e.id LIMIT 1", (code, day),
    ).fetchone()
    return int(row[0]) if row else None


def _at_eastern(day: str, hhmm: str | None) -> str | None:
    if hhmm is None:
        return None
    d = date.fromisoformat(day)
    hh, mm = (int(x) for x in hhmm.split(":"))
    return to_utc_iso(datetime(d.year, d.month, d.day, hh, mm, tzinfo=EASTERN))
