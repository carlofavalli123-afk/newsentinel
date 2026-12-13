"""Calendar derivation, storage and import. All values are SYNTHETIC test data."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from newsintel.calendar import importers, store
from newsintel.calendar.catalogue import BY_CODE, CATALOGUE
from newsintel.calendar.derive import VintageTable, derive_releases, headline, scheduled_utc
from newsintel.providers.ffexport import WeeklyEvent
from newsintel.providers.fred import ReleaseDate
from newsintel.providers.fred import VintageObservation as V
from newsintel.sync.pipeline import prepare_database

END = "9999-12-31"


def cpi_vintages():
    # Index levels: Dec 100.0, Jan first printed 100.3 on 2025-02-12, revised to 100.4 on
    # 2025-03-12 when Feb (100.6) is first printed.
    return [
        V("2024-01-01", 97.0, "2024-02-13", END),
        V("2024-12-01", 100.0, "2025-01-15", END),
        V("2025-01-01", 100.3, "2025-02-12", "2025-03-11"),
        V("2025-01-01", 100.4, "2025-03-12", END),
        V("2025-02-01", 100.6, "2025-03-12", END),
    ]


def test_headline_uses_only_values_known_that_day():
    defn = BY_CODE["US_CPI_MOM"]
    t = VintageTable(cpi_vintages())
    assert headline(defn, t, "2025-01-01", "2025-02-12") == 0.3
    assert headline(defn, t, "2025-01-01", "2025-03-12") == 0.4   # revised
    assert headline(defn, t, "2025-02-01", "2025-02-12") is None  # not published yet


def test_derive_releases_actual_previous_and_revisions():
    recs = {r.period: r for r in derive_releases(BY_CODE["US_CPI_MOM"], cpi_vintages(), "2025-01-01")}
    jan, feb = recs["2025-01-01"], recs["2025-02-01"]
    assert (jan.release_date, jan.actual) == ("2025-02-12", 0.3)
    assert [(r.vintage_date, r.value) for r in jan.revisions] == [("2025-03-12", 0.4)]
    assert jan.scheduled_at_utc == "2025-02-12T13:30:00Z"     # 08:30 ET in winter
    # Feb's "previous" is Jan as known the day before Feb's release: the first print.
    assert feb.previous == 0.3
    assert abs(feb.actual - 0.2) < 1e-9


def test_yoy_headline():
    defn = BY_CODE["US_CPI_YOY"]
    t = VintageTable(cpi_vintages())
    assert headline(defn, t, "2025-01-01", "2025-02-12") == round((100.3 / 97.0 - 1) * 100, 1)


def test_implausible_release_date_leaves_time_unknown():
    when, source = scheduled_utc(BY_CODE["US_CPI_MOM"], "2025-01-01", "2025-06-30")
    assert when is None and "outside expected" in source
    when, source = scheduled_utc(BY_CODE["US_CPI_MOM"], "2025-01-01", "2025-02-15")  # Saturday
    assert when is None and "weekend" in source


def test_summer_time_conversion():
    when, _ = scheduled_utc(BY_CODE["US_CPI_MOM"], "2025-06-01", "2025-07-15")
    assert when == "2025-07-15T12:30:00Z"   # 08:30 EDT


def test_catalogue_is_consistent():
    codes = [e.code for e in CATALOGUE]
    assert len(codes) == len(set(codes))
    for e in CATALOGUE:
        assert e.category in {"inflation", "employment", "fed", "growth", "treasury", "other"}
        assert e.importance in {"low", "medium", "high"}


# ---------------------------------------------------------------- storage and import
class FakeFred:
    api_key = "synthetic"

    def __init__(self, vintages, future=()):
        self._vintages = vintages
        self._future = future

    def vintages(self, series_id, start=None):
        return self._vintages

    def series_release_id(self, series_id):
        return 10

    def release_dates(self, release_id, start=None):
        return [ReleaseDate(10, d) for d in self._future]


@pytest.fixture
def cal(db):
    prepare_database(db)
    return db


def _future_day(days=10):
    d = datetime.now(UTC).date() + timedelta(days=days)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d.isoformat()


def test_import_is_idempotent_and_keeps_revisions(cal):
    fred = FakeFred(cpi_vintages())
    defs = [BY_CODE["US_CPI_MOM"]]
    first = importers.import_economic_series(cal, fred, "CPIAUCSL", defs, "2025-01-01")
    second = importers.import_economic_series(cal, fred, "CPIAUCSL", defs, "2025-01-01")
    assert first.observations > 0 and second.observations == 0
    rows = cal.execute(
        "SELECT o.value, o.value_status FROM event_observations o JOIN events e ON e.id=o.event_id "
        "WHERE e.reference_period='2025-01-01' AND o.kind='actual' ORDER BY o.id").fetchall()
    assert [tuple(r) for r in rows] == [(0.3, "preliminary"), (0.4, "revised")]
    status = cal.execute("SELECT status, history_tier FROM events WHERE reference_period='2025-01-01'").fetchone()
    assert tuple(status) == ("released", "core")


def test_future_release_is_adopted_when_published(cal):
    day = _future_day()
    importers.import_economic_series(cal, FakeFred([], future=[day]), "CPIAUCSL",
                                     [BY_CODE["US_CPI_MOM"]], "2025-01-01")
    assert cal.execute("SELECT reference_period FROM events").fetchone()[0] == f"release:{day}"
    key = store.EventKey("US_CPI_MOM", day, "2026-11-01")
    store.upsert_event(cal, key, scheduled_at_utc=None, time_source="x", schedule_provider="fred")
    rows = cal.execute("SELECT reference_period, scheduled_at_utc FROM events").fetchall()
    assert len(rows) == 1 and rows[0][0] == "2026-11-01" and rows[0][1] is not None


def test_weekly_consensus_capture(cal):
    day = _future_day(3)
    when = datetime.fromisoformat(f"{day}T13:30:00+00:00").strftime("%Y-%m-%dT%H:%M:%SZ")

    class FakeWeekly:
        def this_week(self, country="USD"):
            return [WeeklyEvent("Non-Farm Employment Change", "USD", when, "High", "164K", 164000.0,
                                "227K", 227000.0, "K")]

    stats = importers.capture_weekly_consensus(cal, FakeWeekly())
    assert stats.consensus == 1
    value = cal.execute("SELECT value FROM consensus_snapshots").fetchone()[0]
    assert value == 164.0   # stored in thousands, like the NFP actual
    again = importers.capture_weekly_consensus(cal, FakeWeekly())
    assert again.consensus == 0  # unchanged forecast is not stored twice


def test_consensus_after_release_is_not_stored(cal):
    key = store.EventKey("US_NFP", "2025-01-10", "2024-12-01")
    event_id = store.upsert_event(cal, key, scheduled_at_utc="2025-01-10T13:30:00Z",
                                  time_source="x", schedule_provider="fred")
    assert not store.add_consensus(cal, event_id, 150.0, "150K", "2025-01-10T13:31:00Z", "ffexport")
    assert cal.execute("SELECT COUNT(*) FROM consensus_snapshots").fetchone()[0] == 0


def test_missing_value_stored_as_missing(cal):
    key = store.EventKey("US_NFP", "2025-01-10", "2024-12-01")
    event_id = store.upsert_event(cal, key, scheduled_at_utc=None, time_source="x",
                                  schedule_provider="fred")
    store.add_observation(cal, event_id, "previous", None, "final", "fred", vintage_date=None,
                          source_ref=None)
    row = cal.execute("SELECT value, value_status, missing_reason FROM event_observations").fetchone()
    assert row[0] is None and row[1] == "missing" and row[2]


def test_history_tier(cal):
    assert store.history_tier("2024-12-31") == "extended"
    assert store.history_tier("2025-01-01") == "core"
    assert date.fromisoformat(store.EXTENDED_START) == date(2017, 12, 1)
