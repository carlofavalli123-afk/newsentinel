"""Test fixtures. All data created here is SYNTHETIC and exists only to test the code."""

from __future__ import annotations

import pytest

from newsintel.db import apply_migrations, connect

SYNTHETIC = "SYNTHETIC TEST DATA"
T0 = "2026-01-01T00:00:00Z"


@pytest.fixture
def db(tmp_path):
    conn = connect(tmp_path / "test.sqlite3")
    apply_migrations(conn)
    yield conn
    conn.close()


@pytest.fixture
def seeded(db):
    """A provider, event type, scheduled event and model version (all synthetic)."""
    db.execute(
        "INSERT INTO providers(id, code, name, licence_note, created_at_utc) VALUES (1, ?, ?, ?, ?)",
        ("synthetic", SYNTHETIC, SYNTHETIC, T0),
    )
    db.execute(
        "INSERT INTO event_types(id, code, name, category, importance, created_at_utc) "
        "VALUES (1, 'TEST_EVENT', ?, 'inflation', 'high', ?)",
        (SYNTHETIC, T0),
    )
    db.execute(
        "INSERT INTO events(id, event_type_id, reference_period, scheduled_at_utc, scheduled_date,"
        " time_known, history_tier, created_at_utc, updated_at_utc) "
        "VALUES (1, 1, '2026-01', '2026-02-11T13:30:00Z', '2026-02-11', 1, 'core', ?, ?)",
        (T0, T0),
    )
    db.execute(
        "INSERT INTO instruments(id, provider_id, provider_symbol, canonical, price_side, "
        "created_at_utc) VALUES (1, 1, 'SYN/USD', 'XAUUSD', 'bid', ?)",
        (T0,),
    )
    db.execute(
        "INSERT INTO model_versions(id, label, kind, params_json, status, created_at_utc) "
        "VALUES (1, 'test-v1', 'statistical', '{}', 'active', ?)",
        (T0,),
    )
    return db
