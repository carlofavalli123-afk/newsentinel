import json
import sqlite3

from newsintel.__main__ import main
from newsintel.db.backup import create_backup, list_backups, restore_backup
from newsintel.db.export import export_csv, export_json
from newsintel.db.integrity import check_integrity


def test_backup_is_valid_and_rotated(seeded, tmp_path):
    folder = tmp_path / "backups"
    for _ in range(4):
        create_backup(seeded, folder, keep=2)
    backups = list_backups(folder)
    assert len(backups) == 2
    copy = sqlite3.connect(str(backups[-1]))
    assert copy.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 1
    copy.close()


def test_restore_keeps_previous_file(seeded, tmp_path):
    backup = create_backup(seeded, tmp_path / "b", keep=3)
    target = tmp_path / "restored.sqlite3"
    target.write_bytes(b"")
    restore_backup(backup, target)
    assert (tmp_path / "restored.sqlite3.pre-restore").exists()
    conn = sqlite3.connect(str(target))
    assert conn.execute("SELECT code FROM providers").fetchone()[0] == "synthetic"
    conn.close()


def test_integrity_ok(seeded):
    assert check_integrity(seeded).ok


def test_export_null_stays_empty_not_zero(seeded, tmp_path):
    seeded.execute(
        "INSERT INTO event_observations(event_id, kind, value, value_status, missing_reason,"
        " provider_id, retrieved_at_utc) VALUES (1, 'previous', NULL, 'missing', 'n/a', 1, "
        "'2026-01-01T00:00:00Z')"
    )
    n = export_csv(seeded, "event_observations", tmp_path / "o.csv")
    assert n == 1
    line = (tmp_path / "o.csv").read_text().splitlines()[1].split(",")
    assert line[3] == ""  # value column
    export_json(seeded, "event_observations", tmp_path / "o.json")
    data = json.loads((tmp_path / "o.json").read_text())
    assert data["rows"][0]["value"] is None


def test_cli_init_check_backup_export(tmp_path, capsys):
    assert main(["--data-dir", str(tmp_path), "init-db"]) == 0
    assert main(["--data-dir", str(tmp_path), "check"]) == 0
    assert main(["--data-dir", str(tmp_path), "backup"]) == 0
    assert main(["--data-dir", str(tmp_path), "export", "events", "--format", "json"]) == 0
    out = capsys.readouterr().out
    assert "Integrity check passed" in out and "Exported 0 rows" in out
