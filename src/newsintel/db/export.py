"""CSV and JSON export of any NEWSINTEL table."""

from __future__ import annotations

import csv
import json
import sqlite3
from pathlib import Path

EXPORTABLE_TABLES = (
    "providers", "instruments", "price_bars", "event_types", "events", "event_observations",
    "consensus_snapshots", "model_expectations", "dataset_versions", "model_versions",
    "training_runs", "predictions", "prediction_horizons", "evaluations", "notifications",
    "sync_runs", "sync_unit_results", "event_reactions", "performance_snapshots",
)


def _rows(conn: sqlite3.Connection, table: str) -> tuple[list[str], list[tuple]]:
    if table not in EXPORTABLE_TABLES:
        raise ValueError(f"unknown table: {table}")
    cursor = conn.execute(f'SELECT * FROM "{table}"')  # name checked against allow-list
    columns = [d[0] for d in cursor.description]
    return columns, [tuple(r) for r in cursor.fetchall()]


def export_csv(conn: sqlite3.Connection, table: str, target: Path) -> int:
    columns, rows = _rows(conn, table)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(columns)
        # NULL is written as an empty field, never as 0.
        writer.writerows(["" if v is None else v for v in row] for row in rows)
    return len(rows)


def export_json(conn: sqlite3.Connection, table: str, target: Path) -> int:
    columns, rows = _rows(conn, table)
    target.parent.mkdir(parents=True, exist_ok=True)
    records = [dict(zip(columns, row, strict=True)) for row in rows]
    with target.open("w", encoding="utf-8") as fh:
        json.dump({"table": table, "rows": records}, fh, ensure_ascii=False, indent=2)
    return len(rows)
