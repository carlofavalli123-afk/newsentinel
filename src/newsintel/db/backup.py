"""Consistent online backups using SQLite's backup API, with rotation.

Rotation only removes NEWSINTEL's own backup copies, never records inside the database.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from newsintel.timeutil import utc_now

BACKUP_PREFIX = "newsintel-backup-"


def create_backup(conn: sqlite3.Connection, backup_dir: Path, keep: int = 10) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = utc_now().strftime("%Y%m%dT%H%M%SZ")
    target = backup_dir / f"{BACKUP_PREFIX}{stamp}.sqlite3"
    counter = 1
    while target.exists():
        target = backup_dir / f"{BACKUP_PREFIX}{stamp}-{counter}.sqlite3"
        counter += 1
    dest = sqlite3.connect(str(target))
    try:
        conn.backup(dest)
    finally:
        dest.close()
    _verify(target)
    _rotate(backup_dir, keep)
    return target


def list_backups(backup_dir: Path) -> list[Path]:
    if not backup_dir.is_dir():
        return []
    return sorted(backup_dir.glob(f"{BACKUP_PREFIX}*.sqlite3"))


def restore_backup(backup: Path, database_path: Path) -> None:
    """Replace the database with ``backup``. The current file is kept as ``.pre-restore``."""
    _verify(backup)
    if database_path.exists():
        aside = database_path.with_suffix(database_path.suffix + ".pre-restore")
        src = sqlite3.connect(str(database_path))
        dst = sqlite3.connect(str(aside))
        try:
            src.backup(dst)
        finally:
            src.close()
            dst.close()
    src = sqlite3.connect(str(backup))
    dst = sqlite3.connect(str(database_path))
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()


def _verify(path: Path) -> None:
    conn = sqlite3.connect(str(path))
    try:
        result = conn.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        conn.close()
    if result != "ok":
        raise RuntimeError(f"backup {path.name} failed integrity check: {result}")


def _rotate(backup_dir: Path, keep: int) -> None:
    backups = list_backups(backup_dir)
    for old in backups[: max(0, len(backups) - keep)]:
        old.unlink()
