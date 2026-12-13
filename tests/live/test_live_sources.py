"""Live checks against the real free data sources.

Run with NEWSINTEL_LIVE_TESTS=1. Each test downloads a small, real sample and checks its
shape. Keyed providers are skipped, with the reason shown, when no key is configured.
"""

from __future__ import annotations

import os
from datetime import UTC, date, datetime, timedelta

import pytest

from newsintel.providers import bea, bls, dukascopy, fed, ffexport, fred, treasury

pytestmark = pytest.mark.skipif(
    os.environ.get("NEWSINTEL_LIVE_TESTS") != "1", reason="live tests disabled"
)


def _key(name: str) -> str | None:
    return os.environ.get(f"NEWSINTEL_{name}_API_KEY") or None


def _last_weekday() -> date:
    day = datetime.now(UTC).date() - timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def test_fred_keyless_csv_daily_yield():
    with fred.make_http() as http:
        obs = fred.FredClient(None, http).graph_csv("DGS10")
    recent = [o for o in obs if o.date >= "2025-01-01" and o.value is not None]
    assert len(recent) > 200
    assert all(0 < o.value < 20 for o in recent)


@pytest.mark.skipif(not _key("FRED"), reason="NEWSINTEL_FRED_API_KEY not set")
def test_fred_api_vintages():
    with fred.make_http() as http:
        client = fred.FredClient(_key("FRED"), http)
        vintages = client.vintages("PAYEMS", start=date(2025, 1, 1))
        release_id = client.series_release_id("CPIAUCSL")
        dates = client.release_dates(release_id, start=date(2025, 1, 1))
    assert len(fred.first_releases(vintages)) >= 10
    assert any(d.date > datetime.now(UTC).date().isoformat() for d in dates), "no future dates"


def test_bls_cpi():
    with bls.make_http() as http:
        obs = bls.BlsClient(_key("BLS"), http).fetch(["CUUR0000SA0"], 2025, 2026)
    assert len(obs) >= 10
    assert all(o.value is None or 200 < o.value < 500 for o in obs)


@pytest.mark.skipif(not _key("BEA"), reason="NEWSINTEL_BEA_API_KEY not set")
def test_bea_pce_price_index():
    with bea.make_http() as http:
        values = bea.BeaClient(_key("BEA"), http).nipa("T20804", "M", [2025])
    assert len(values) > 12


def test_treasury_auctions_and_yields():
    with treasury.make_http() as http:
        client = treasury.TreasuryClient(http)
        auctions = client.auctions(date(2025, 1, 1))
        yields = client.par_yields(2025)
    assert len(auctions) > 100
    assert any(a.security_term == "10-Year" for a in auctions)
    assert len([y for y in yields if y.tenor == "10Y"]) > 200


def test_fed_feeds():
    with fed.make_http() as http:
        client = fed.FedClient(http)
        speeches = client.feed("speeches")
        policy = client.feed("monetary_policy")
    assert speeches and policy
    assert all(i.published_utc for i in speeches)


def test_weekly_export():
    with ffexport.make_http() as http:
        events = ffexport.WeeklyExportClient(http).this_week()
    assert events, "no USD events this week"
    assert any(e.scheduled_utc for e in events)


def test_dukascopy_minute_candles():
    day = _last_weekday()
    with dukascopy.make_http() as http:
        client = dukascopy.DukascopyClient(http)
        gold = client.minute_candles("XAUUSD", day)
        dxy = client.minute_candles("DOLLARIDXUSD", day)
    assert len(gold) > 500, f"only {len(gold)} XAUUSD candles on {day}"
    assert len(dxy) > 300, f"only {len(dxy)} dollar index candles on {day}"


# ---------------------------------------------------------------- catalogue checks
from newsintel.calendar.catalogue import CATALOGUE  # noqa: E402


@pytest.mark.parametrize("defn", [e for e in CATALOGUE if e.fred_series and e.raw_range],
                         ids=lambda e: f"{e.code}:{e.fred_series}")
def test_catalogue_series_exist_with_expected_units(defn):
    """Every FRED series the catalogue uses exists, and its latest value has the magnitude
    the catalogue assumes (this is what catches a units mistake, e.g. persons vs thousands)."""
    with fred.make_http() as http:
        obs = fred.FredClient(None, http).graph_csv(defn.fred_series)
    latest = [o for o in obs if o.value is not None][-1]
    low, high = defn.raw_range
    assert low <= latest.value <= high, f"{defn.fred_series} latest {latest}"


def test_end_to_end_small_sync(tmp_path):
    """Run the real pipeline for yields and two weeks of prices into a scratch database."""
    from newsintel.config.settings import load_settings
    from newsintel.db import apply_migrations, connect
    from newsintel.sync import pipeline
    from newsintel.sync.engine import SyncEngine

    settings = load_settings(tmp_path)
    conn = connect(settings.database_path)
    apply_migrations(conn)
    pipeline.prepare_database(conn)
    clients = pipeline.Clients.create(settings)
    since = (datetime.now(UTC).date() - timedelta(days=14)).isoformat()
    try:
        units = [pipeline.yields_unit(clients, since),
                 pipeline.price_unit(clients, "XAUUSD", "gold", since),
                 pipeline.simple_unit("auctions", "auctions", lambda c: __import__(
                     "newsintel.calendar.importers", fromlist=["x"]).import_auctions(
                     c, clients.treasury, since)),
                 pipeline.simple_unit("fed", "fed", lambda c: __import__(
                     "newsintel.calendar.importers", fromlist=["x"]).import_fed_feeds(c, clients.fed)),
                 pipeline.simple_unit("consensus", "consensus", lambda c: __import__(
                     "newsintel.calendar.importers", fromlist=["x"]).capture_weekly_consensus(
                     c, clients.weekly))]
        progress = SyncEngine(conn, units).run()
    finally:
        clients.close()
    assert not progress.failed, progress.failed
    bars = conn.execute("SELECT COUNT(*) FROM price_bars WHERE timeframe='1m'").fetchone()[0]
    assert bars > 3000
    events = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    assert events > 0
    print(f"synced {bars} gold minute bars and {events} events")
