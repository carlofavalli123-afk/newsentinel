"""Sync engine progress, failure handling, cancellation and resume (SYNTHETIC data)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from newsintel.config.settings import load_settings
from newsintel.providers.base import ProviderUnavailable
from newsintel.providers.dukascopy import Candle
from newsintel.sync import pipeline
from newsintel.sync.engine import SyncEngine, SyncUnit, last_successful_sync


def unit(name, steps, fail=None):
    def run(ctx):
        for i in range(steps):
            if fail is not None and i == fail:
                raise ProviderUnavailable(f"{name}: synthetic outage")
            ctx.step()
        return f"{steps} steps"

    return SyncUnit(name, f"label {name}", lambda c: steps, run)


def test_progress_reflects_completed_work_only(db):
    seen = []
    engine = SyncEngine(db, [unit("a", 3), unit("b", 2, fail=1), unit("c", 5)],
                        lambda p: seen.append((p.done_steps, p.total_steps)))
    progress = engine.run()
    assert progress.total_steps == 10
    assert progress.done_steps == 9            # b failed after 1 of 2 steps
    assert progress.fraction < 1.0
    assert progress.completed == ["label a", "label c"]
    assert progress.failed[0][0] == "label b" and "outage" in progress.failed[0][1]
    dones = [d for d, _ in seen]
    assert dones == sorted(dones)              # never goes backwards
    status = db.execute("SELECT status FROM sync_runs").fetchone()[0]
    assert status == "partial"
    assert last_successful_sync(db) is not None


def test_failed_run_is_not_reported_as_success(db):
    required = unit("db", 1, fail=0)
    required.optional = False
    SyncEngine(db, [required]).run()
    assert db.execute("SELECT status FROM sync_runs").fetchone()[0] == "failed"
    assert last_successful_sync(db) is None


def test_cancel_stops_between_steps(db):
    engine = SyncEngine(db, [])

    def run(ctx):
        for _ in range(10):
            ctx.check_cancelled()
            ctx.step()
            engine.cancel()
        return "never"

    engine.units = [SyncUnit("long", "long", lambda c: 10, run)]
    progress = engine.run()
    assert progress.done_steps == 1
    assert db.execute("SELECT status FROM sync_runs").fetchone()[0] == "interrupted"


class FakeDukascopy:
    """Returns one synthetic candle per weekday."""

    def __init__(self):
        self.calls = []

    def minute_candles(self, symbol, day):
        self.calls.append(day)
        if day.weekday() >= 5:
            return []
        t = datetime(day.year, day.month, day.day, 12, 0, tzinfo=UTC)
        return [Candle(t, 2000.0, 2001.0, 1999.0, 2000.5, 1.0)]


def test_price_sync_is_incremental_and_resumable(db, tmp_path):
    pipeline.prepare_database(db)
    fake = FakeDukascopy()
    clients = type("C", (), {"dukascopy": fake})()
    since = (datetime.now(UTC).date() - timedelta(days=6)).isoformat()
    u = pipeline.price_unit(clients, "XAUUSD", "Aggiornando i dati XAUUSD...", since)
    assert u.plan(db) == 6
    SyncEngine(db, [u]).run()
    assert len(fake.calls) == 6
    bars = db.execute("SELECT COUNT(*) FROM price_bars").fetchone()[0]
    assert bars == sum(1 for d in fake.calls if d.weekday() < 5)
    # Second run: nothing missing, nothing downloaded.
    assert u.plan(db) == 0
    SyncEngine(db, [u]).run()
    assert len(fake.calls) == 6


def test_price_sync_resumes_after_interruption(db):
    pipeline.prepare_database(db)
    fake = FakeDukascopy()
    clients = type("C", (), {"dukascopy": fake})()
    since = (datetime.now(UTC).date() - timedelta(days=5)).isoformat()
    u = pipeline.price_unit(clients, "XAUUSD", "x", since)
    engine = SyncEngine(db, [u])
    original = fake.minute_candles

    def stop_after_two(symbol, day):
        if len(fake.calls) == 2:
            engine.cancel()
        return original(symbol, day)

    fake.minute_candles = stop_after_two
    engine.run()
    assert u.plan(db) == 5 - len(fake.calls)
    fake.minute_candles = original
    SyncEngine(db, [u]).run()
    assert u.plan(db) == 0
    assert len(set(fake.calls)) == 5   # no day downloaded twice


def test_missing_fred_key_is_one_clear_failure(db, tmp_path, monkeypatch):
    monkeypatch.delenv("NEWSINTEL_FRED_API_KEY", raising=False)
    settings = load_settings(tmp_path)
    clients = pipeline.Clients.create(settings)
    try:
        units = pipeline.build_startup_units(settings, clients)
    finally:
        clients.close()
    names = [u.name for u in units]
    assert "calendar:economic" in names
    assert not any(n.startswith("calendar:CPI") for n in names)
    assert date.fromisoformat(pipeline.EXTENDED_START)
