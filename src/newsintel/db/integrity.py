"""Database integrity checks run at every startup."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field


@dataclass
class IntegrityReport:
    ok: bool
    problems: list[str] = field(default_factory=list)


def check_integrity(conn: sqlite3.Connection) -> IntegrityReport:
    problems: list[str] = []
    rows = [r[0] for r in conn.execute("PRAGMA integrity_check").fetchall()]
    if rows != ["ok"]:
        problems.extend(f"integrity_check: {r}" for r in rows)
    for row in conn.execute("PRAGMA foreign_key_check").fetchall():
        problems.append(f"foreign key violation in {row[0]} rowid={row[1]} -> {row[2]}")

    # Prediction hashes: any mismatch means a record was altered outside NEWSINTEL.
    from newsintel.db.predictions import verify_all_predictions

    problems.extend(verify_all_predictions(conn))
    return IntegrityReport(ok=not problems, problems=problems)
