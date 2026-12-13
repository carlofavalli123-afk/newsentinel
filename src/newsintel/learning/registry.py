"""Model registry: versions, the active model, promotion and rollback.

Exactly one model version is active. Model versions are never deleted; a replaced version
is marked retired and can be re-activated (rollback).
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass

from newsintel.timeutil import utc_now_iso

BASELINE_LABEL = "stat-v1"
BASELINE_PARAMS = {"prior_weight": 10.0, "reaction_method": "r1"}


@dataclass(frozen=True)
class ModelVersion:
    id: int
    label: str
    kind: str
    params: dict
    status: str
    dataset_version_id: int | None


def _row(r) -> ModelVersion:
    return ModelVersion(r["id"], r["label"], r["kind"], json.loads(r["params_json"]),
                        r["status"], r["dataset_version_id"])


def ensure_baseline(conn: sqlite3.Connection) -> ModelVersion:
    """Register the statistical baseline, active when nothing else is."""
    conn.execute(
        "INSERT OR IGNORE INTO model_versions(label, kind, params_json, status, created_at_utc)"
        " VALUES (?, 'statistical', ?, 'candidate', ?)",
        (BASELINE_LABEL, json.dumps(BASELINE_PARAMS, sort_keys=True), utc_now_iso()))
    if active_model(conn) is None:
        conn.execute("UPDATE model_versions SET status='active' WHERE label=?", (BASELINE_LABEL,))
    return active_model(conn)


def active_model(conn: sqlite3.Connection) -> ModelVersion | None:
    r = conn.execute("SELECT * FROM model_versions WHERE status='active'").fetchone()
    return _row(r) if r else None


def get_model(conn: sqlite3.Connection, label: str) -> ModelVersion | None:
    r = conn.execute("SELECT * FROM model_versions WHERE label=?", (label,)).fetchone()
    return _row(r) if r else None


def list_models(conn: sqlite3.Connection) -> list[ModelVersion]:
    return [_row(r) for r in conn.execute("SELECT * FROM model_versions ORDER BY id")]


def register_candidate(conn: sqlite3.Connection, label: str, kind: str, params: dict,
                       dataset_version_id: int | None) -> ModelVersion:
    conn.execute(
        "INSERT INTO model_versions(label, kind, dataset_version_id, params_json, status,"
        " created_at_utc) VALUES (?, ?, ?, ?, 'candidate', ?)",
        (label, kind, dataset_version_id, json.dumps(params, sort_keys=True), utc_now_iso()))
    return get_model(conn, label)


def promote(conn: sqlite3.Connection, label: str) -> None:
    """Make ``label`` the active model; the previous active model is retired."""
    target = get_model(conn, label)
    if target is None:
        raise KeyError(label)
    conn.execute("UPDATE model_versions SET status='retired' WHERE status='active'")
    conn.execute("UPDATE model_versions SET status='active' WHERE label=?", (label,))


def reject(conn: sqlite3.Connection, label: str) -> None:
    conn.execute("UPDATE model_versions SET status='rejected' WHERE label=? AND "
                 "status='candidate'", (label,))


def rollback(conn: sqlite3.Connection) -> ModelVersion | None:
    """Re-activate the most recently retired model."""
    r = conn.execute("SELECT label FROM model_versions WHERE status='retired' "
                     "ORDER BY id DESC LIMIT 1").fetchone()
    if r is None:
        return None
    promote(conn, r[0])
    return active_model(conn)
