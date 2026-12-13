"""Immutable prediction storage.

A prediction and its horizons are written in one transaction, together with a SHA-256
hash of their canonical content. SQLite triggers forbid UPDATE and DELETE; the hash lets
the startup integrity check detect any change made outside NEWSINTEL.
"""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from dataclasses import asdict, dataclass

from newsintel.timeutil import is_utc_iso

HORIZONS_MINUTES = (5, 15, 30, 60, 120, 240)
DIRECTIONS = ("LONG", "SHORT", "NEUTRAL")
_PROB_TOLERANCE = 1e-9


@dataclass(frozen=True)
class HorizonForecast:
    horizon_minutes: int
    sample_size: int
    direction: str | None = None
    p_long: float | None = None
    p_short: float | None = None
    p_neutral: float | None = None
    confidence: float | None = None
    expected_move_usd: float | None = None
    expected_move_pct: float | None = None
    expected_range_usd: float | None = None
    p_large_spike: float | None = None
    p_reversal: float | None = None
    p_continuation: float | None = None
    insufficient_reason: str | None = None

    @property
    def status(self) -> str:
        return "insufficient_data" if self.insufficient_reason else "ok"

    @classmethod
    def insufficient(cls, horizon_minutes: int, sample_size: int, reason: str) -> HorizonForecast:
        return cls(horizon_minutes=horizon_minutes, sample_size=sample_size,
                   insufficient_reason=reason)

    def validate(self) -> None:
        if self.horizon_minutes not in HORIZONS_MINUTES:
            raise ValueError(f"unsupported horizon: {self.horizon_minutes}")
        if self.sample_size < 0:
            raise ValueError("sample_size cannot be negative")
        probs = (self.p_long, self.p_short, self.p_neutral)
        if self.insufficient_reason:
            if any(p is not None for p in probs) or self.direction or self.confidence is not None:
                raise ValueError("an INSUFFICIENT DATA horizon cannot carry probabilities")
            return
        if any(p is None or not math.isfinite(p) or p < 0 or p > 1 for p in probs):
            raise ValueError("probabilities must be finite values in [0, 1]")
        if abs(sum(probs) - 1.0) >= _PROB_TOLERANCE:  # type: ignore[arg-type]
            raise ValueError(f"probabilities must total 100%, got {sum(probs)!r}")  # type: ignore[arg-type]
        if self.direction not in DIRECTIONS:
            raise ValueError(f"direction must be one of {DIRECTIONS}")
        if self.confidence is None or not 0 <= self.confidence <= 100:
            raise ValueError("confidence must be in [0, 100]")


@dataclass(frozen=True)
class PredictionRecord:
    event_id: int
    model_version_id: int
    generated_at_utc: str
    data_cutoff_utc: str
    context: dict
    explanation: dict
    data_quality: str
    horizons: tuple[HorizonForecast, ...]

    def validate(self) -> None:
        for stamp in (self.generated_at_utc, self.data_cutoff_utc):
            if not is_utc_iso(stamp):
                raise ValueError(f"timestamp must be UTC ISO: {stamp!r}")
        if self.data_cutoff_utc > self.generated_at_utc:
            raise ValueError("data cutoff cannot be later than generation time")
        if self.data_quality not in ("complete", "partial", "poor"):
            raise ValueError("data_quality must be complete, partial or poor")
        minutes = [h.horizon_minutes for h in self.horizons]
        if sorted(minutes) != sorted(set(minutes)) or not minutes:
            raise ValueError("each horizon must appear exactly once")
        for horizon in self.horizons:
            horizon.validate()


def normalise_probabilities(p_long: float, p_short: float, p_neutral: float) -> tuple[float, ...]:
    """Scale model outputs so they total exactly 1 (the neutral share absorbs rounding)."""
    values = (p_long, p_short, p_neutral)
    if any(v < 0 or not math.isfinite(v) for v in values):
        raise ValueError("probabilities must be finite and non-negative")
    total = sum(values)
    if total <= 0:
        raise ValueError("probabilities sum to zero")
    long_, short_ = p_long / total, p_short / total
    return long_, short_, max(0.0, 1.0 - long_ - short_)


def canonical_hash(
    event_id: int, model_version_id: int, generated_at_utc: str, data_cutoff_utc: str,
    context_json: str, explanation_json: str, data_quality: str, horizons: list[dict],
) -> str:
    payload = {
        "event_id": event_id,
        "model_version_id": model_version_id,
        "generated_at_utc": generated_at_utc,
        "data_cutoff_utc": data_cutoff_utc,
        "context_json": context_json,
        "explanation_json": explanation_json,
        "data_quality": data_quality,
        "horizons": sorted(horizons, key=lambda h: h["horizon_minutes"]),
    }
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


_HORIZON_COLUMNS = (
    "horizon_minutes", "status", "direction", "p_long", "p_short", "p_neutral", "confidence",
    "expected_move_usd", "expected_move_pct", "expected_range_usd", "p_large_spike",
    "p_reversal", "p_continuation", "sample_size", "insufficient_reason",
)


def _horizon_row(h: HorizonForecast) -> dict:
    data = asdict(h)
    data["status"] = h.status
    return {c: data[c] for c in _HORIZON_COLUMNS}


def insert_prediction(conn: sqlite3.Connection, record: PredictionRecord) -> int:
    """Validate and store a prediction. Returns its id. The row can never be changed."""
    record.validate()
    context_json = json.dumps(record.context, sort_keys=True, allow_nan=False)
    explanation_json = json.dumps(record.explanation, sort_keys=True, allow_nan=False)
    horizon_rows = [_horizon_row(h) for h in record.horizons]
    digest = canonical_hash(
        record.event_id, record.model_version_id, record.generated_at_utc,
        record.data_cutoff_utc, context_json, explanation_json, record.data_quality,
        horizon_rows,
    )
    conn.execute("BEGIN IMMEDIATE")
    try:
        cursor = conn.execute(
            "INSERT INTO predictions(event_id, model_version_id, generated_at_utc, "
            "data_cutoff_utc, context_json, explanation_json, data_quality, content_hash) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (record.event_id, record.model_version_id, record.generated_at_utc,
             record.data_cutoff_utc, context_json, explanation_json, record.data_quality,
             digest),
        )
        prediction_id = int(cursor.lastrowid)
        placeholders = ", ".join("?" for _ in range(len(_HORIZON_COLUMNS) + 1))
        conn.executemany(
            f"INSERT INTO prediction_horizons(prediction_id, {', '.join(_HORIZON_COLUMNS)}) "
            f"VALUES ({placeholders})",
            [(prediction_id, *(row[c] for c in _HORIZON_COLUMNS)) for row in horizon_rows],
        )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return prediction_id


def verify_prediction(conn: sqlite3.Connection, prediction_id: int) -> bool:
    row = conn.execute("SELECT * FROM predictions WHERE id = ?", (prediction_id,)).fetchone()
    if row is None:
        raise KeyError(prediction_id)
    horizons = [
        {c: h[c] for c in _HORIZON_COLUMNS}
        for h in conn.execute(
            "SELECT * FROM prediction_horizons WHERE prediction_id = ?", (prediction_id,)
        )
    ]
    expected = canonical_hash(
        row["event_id"], row["model_version_id"], row["generated_at_utc"],
        row["data_cutoff_utc"], row["context_json"], row["explanation_json"],
        row["data_quality"], horizons,
    )
    return expected == row["content_hash"]


def verify_all_predictions(conn: sqlite3.Connection) -> list[str]:
    problems = []
    for (prediction_id,) in conn.execute("SELECT id FROM predictions").fetchall():
        if not verify_prediction(conn, prediction_id):
            problems.append(f"prediction {prediction_id} does not match its content hash")
    return problems
