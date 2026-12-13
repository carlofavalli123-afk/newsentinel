import pytest

from newsintel.db import apply_migrations, connect, current_version
from newsintel.db import migrate as migrate_mod


def test_fresh_database_reaches_latest(db):
    assert current_version(db) == len(migrate_mod.load_migrations())


def test_reapplying_is_a_no_op(db):
    assert apply_migrations(db) == []


def test_changed_migration_is_refused(tmp_path, monkeypatch):
    conn = connect(tmp_path / "x.sqlite3")
    apply_migrations(conn)
    original = migrate_mod.load_migrations

    def tampered():
        ms = original()
        return [migrate_mod.Migration(m.version, m.name, m.sql + "\n-- edit") for m in ms]

    monkeypatch.setattr(migrate_mod, "load_migrations", tampered)
    with pytest.raises(RuntimeError, match="changed after it was applied"):
        apply_migrations(conn)
    conn.close()


def test_pragmas(db):
    assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
