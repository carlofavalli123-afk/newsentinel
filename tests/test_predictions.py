"""Prediction immutability, probability rules and leakage guards (synthetic data)."""

import sqlite3

import pytest

from newsintel.db.integrity import check_integrity
from newsintel.db.predictions import (
    HORIZONS_MINUTES,
    HorizonForecast,
    PredictionRecord,
    insert_prediction,
    normalise_probabilities,
    verify_prediction,
)


def _ok(minutes, p=(0.5, 0.3, 0.2)):
    return HorizonForecast(minutes, sample_size=40, direction="LONG", p_long=p[0],
                           p_short=p[1], p_neutral=p[2], confidence=55.0)


def _record(**overrides):
    base = dict(
        event_id=1, model_version_id=1,
        generated_at_utc="2026-02-11T13:00:00Z", data_cutoff_utc="2026-02-11T12:59:00Z",
        context={"note": "synthetic"}, explanation={"reasons": ["synthetic"]},
        data_quality="partial",
        horizons=tuple(_ok(m) for m in HORIZONS_MINUTES[:-1])
        + (HorizonForecast.insufficient(240, 3, "only 3 comparable events"),),
    )
    base.update(overrides)
    return PredictionRecord(**base)


def test_insert_and_verify(seeded):
    pid = insert_prediction(seeded, _record())
    assert verify_prediction(seeded, pid)
    rows = seeded.execute("SELECT * FROM prediction_horizons WHERE prediction_id=?", (pid,)).fetchall()
    assert len(rows) == 6
    insufficient = [r for r in rows if r["status"] == "insufficient_data"]
    assert len(insufficient) == 1 and insufficient[0]["p_long"] is None


@pytest.mark.parametrize("sql", [
    "UPDATE predictions SET data_quality='complete'",
    "DELETE FROM predictions",
    "UPDATE prediction_horizons SET p_long=0.9",
    "DELETE FROM prediction_horizons",
])
def test_predictions_cannot_be_changed(seeded, sql):
    insert_prediction(seeded, _record())
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        seeded.execute(sql)


def test_tampering_is_detected(seeded):
    pid = insert_prediction(seeded, _record())
    # Simulate an edit made outside NEWSINTEL by dropping the guard trigger.
    seeded.execute("DROP TRIGGER prediction_horizons_no_update")
    seeded.execute("UPDATE prediction_horizons SET p_long=0.6, p_short=0.2 WHERE horizon_minutes=5")
    assert not verify_prediction(seeded, pid)
    report = check_integrity(seeded)
    assert not report.ok and "content hash" in report.problems[0]


def test_probabilities_must_total_one(seeded):
    bad = _record(horizons=(_ok(5, (0.5, 0.3, 0.3)),))
    with pytest.raises(ValueError, match="total 100%"):
        insert_prediction(seeded, bad)


def test_database_rejects_bad_probabilities_even_without_python_checks(seeded):
    seeded.execute(
        "INSERT INTO predictions(id, event_id, model_version_id, generated_at_utc, data_cutoff_utc,"
        " context_json, explanation_json, data_quality, content_hash) VALUES "
        "(99, 1, 1, '2026-02-11T13:00:00Z', '2026-02-11T13:00:00Z', '{}', '{}', 'poor', 'x')"
    )
    with pytest.raises(sqlite3.IntegrityError):
        seeded.execute(
            "INSERT INTO prediction_horizons(prediction_id, horizon_minutes, status, direction,"
            " p_long, p_short, p_neutral, confidence, sample_size) "
            "VALUES (99, 5, 'ok', 'LONG', 0.7, 0.7, 0.1, 50, 10)"
        )


def test_insufficient_horizon_cannot_carry_probabilities():
    h = HorizonForecast(5, 2, p_long=1.0, p_short=0.0, p_neutral=0.0,
                        insufficient_reason="too few")
    with pytest.raises(ValueError, match="INSUFFICIENT DATA"):
        h.validate()


def test_prediction_after_release_is_rejected(seeded):
    late = _record(generated_at_utc="2026-02-11T13:30:00Z", data_cutoff_utc="2026-02-11T13:29:00Z")
    with pytest.raises(sqlite3.IntegrityError, match="before a scheduled release"):
        insert_prediction(seeded, late)


def test_data_cutoff_after_generation_is_rejected(seeded):
    with pytest.raises(ValueError, match="cutoff"):
        insert_prediction(seeded, _record(data_cutoff_utc="2026-02-11T13:05:00Z"))


def test_failed_insert_leaves_nothing_behind(seeded):
    with pytest.raises(sqlite3.IntegrityError):
        insert_prediction(seeded, _record(model_version_id=42))  # unknown model -> FK error
    assert seeded.execute("SELECT COUNT(*) FROM predictions").fetchone()[0] == 0
    assert seeded.execute("SELECT COUNT(*) FROM prediction_horizons").fetchone()[0] == 0


def test_normalise_probabilities_totals_exactly_one():
    p = normalise_probabilities(0.2, 0.2, 0.2)
    assert abs(sum(p) - 1.0) < 1e-12
    with pytest.raises(ValueError):
        normalise_probabilities(0, 0, 0)


def test_evaluation_only_after_horizon_closes(seeded):
    pid = insert_prediction(seeded, _record())
    row = ("v1", "LONG", 2000.0, 2001.0, 1.0, 0.05, 1, 1)
    sql = ("INSERT INTO evaluations(prediction_id, horizon_minutes, evaluated_at_utc, method_version,"
           " actual_direction, start_price, end_price, move_usd, move_pct, price_instrument_id, hit)"
           " VALUES (?, 15, ?, ?, ?, ?, ?, ?, ?, ?, ?)")
    with pytest.raises(sqlite3.IntegrityError, match="horizon has closed"):
        seeded.execute(sql, (pid, "2026-02-11T13:40:00Z", *row))  # 15m horizon ends 13:45
    seeded.execute(sql, (pid, "2026-02-11T13:45:00Z", *row))
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        seeded.execute("UPDATE evaluations SET hit = 0")
