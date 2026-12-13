"""Append-only history, point-in-time consensus and NULL-not-zero rules (synthetic data)."""

import sqlite3

import pytest

T = "2026-01-05T00:00:00Z"


def _obs(db, value, status, reason=None, vintage="2026-02-11"):
    db.execute(
        "INSERT INTO event_observations(event_id, kind, value, value_status, missing_reason,"
        " vintage_date, provider_id, retrieved_at_utc) VALUES (1, 'actual', ?, ?, ?, ?, 1, ?)",
        (value, status, reason, vintage, T),
    )


def test_revision_is_a_new_row(seeded):
    _obs(seeded, 3.1, "preliminary")
    _obs(seeded, 3.2, "revised", vintage="2026-03-11")
    rows = seeded.execute("SELECT value, value_status FROM event_observations ORDER BY id").fetchall()
    assert [tuple(r) for r in rows] == [(3.1, "preliminary"), (3.2, "revised")]
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        seeded.execute("UPDATE event_observations SET value = 3.3")
    with pytest.raises(sqlite3.IntegrityError, match="never deleted"):
        seeded.execute("DELETE FROM event_observations")


def test_missing_value_is_null_with_reason(seeded):
    _obs(seeded, None, "missing", reason="provider returned no data")
    with pytest.raises(sqlite3.IntegrityError):
        _obs(seeded, None, "missing", reason=None, vintage="2026-02-12")
    with pytest.raises(sqlite3.IntegrityError):
        _obs(seeded, 0.0, "missing", reason="x", vintage="2026-02-13")  # 0 is not "missing"
    with pytest.raises(sqlite3.IntegrityError):
        _obs(seeded, None, "final", vintage="2026-02-14")  # a final value cannot be NULL


def test_consensus_must_be_captured_before_release(seeded):
    sql = ("INSERT INTO consensus_snapshots(event_id, value, captured_at_utc, provider_id)"
           " VALUES (1, 2.9, ?, 1)")
    seeded.execute(sql, ("2026-02-09T08:00:00Z",))
    with pytest.raises(sqlite3.IntegrityError, match="not point-in-time"):
        seeded.execute(sql, ("2026-02-11T13:30:00Z",))


@pytest.mark.parametrize("table", ["events", "price_bars", "model_versions"])
def test_history_is_never_deleted(seeded, table):
    seeded.execute(
        "INSERT INTO price_bars(instrument_id, timeframe, open_time_utc, open, high, low, close,"
        " retrieved_at_utc) VALUES (1, '1h', '2026-01-02T00:00:00Z', 10, 11, 9, 10, ?)", (T,)
    )
    with pytest.raises(sqlite3.IntegrityError, match="never deleted"):
        seeded.execute(f"DELETE FROM {table}")


def test_price_bar_sanity_check(seeded):
    sql = ("INSERT INTO price_bars(instrument_id, timeframe, open_time_utc, open, high, low, close,"
           " retrieved_at_utc) VALUES (1, '1m', ?, ?, ?, ?, ?, ?)")
    seeded.execute(sql, ("2026-01-02T00:00:00Z", 10, 11, 9, 10.5, T))
    with pytest.raises(sqlite3.IntegrityError):
        seeded.execute(sql, ("2026-01-02T00:01:00Z", 10, 9, 11, 10, T))  # high < low
