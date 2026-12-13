"""ML model, confidence score and prediction engine (SYNTHETIC data only)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from newsintel.calendar import store
from newsintel.learning import registry
from newsintel.market.store import insert_candles, instrument_id
from newsintel.ml.hybrid import HybridModel, agreement
from newsintel.ml.model import FEATURES, FORBIDDEN, MLModel
from newsintel.predict.confidence import ConfidenceInputs, confidence_score
from newsintel.predict.engine import generate_predictions
from newsintel.providers.dukascopy import Candle
from newsintel.sync.pipeline import prepare_database
from tests.test_stats import synthetic_frame

NOW = datetime(2025, 6, 2, 9, 0, tzinfo=UTC)   # a Monday


def test_ml_features_never_include_outcomes():
    assert not set(FEATURES) & FORBIDDEN


def test_ml_model_learns_and_sums_to_one():
    frame = synthetic_frame(n_events=400)
    model = MLModel().fit(frame)
    assert model.trained
    row = frame[(frame["type_code"] == "TYPE_A") & (frame["horizon"] == 60)].iloc[0]
    fc = model.forecast("TYPE_A", 60, 10.0, row)
    assert sum(fc.probabilities.values()) == pytest.approx(1.0)
    b = model.forecast("TYPE_B", 60, 10.0,
                       frame[(frame["type_code"] == "TYPE_B") & (frame["horizon"] == 60)].iloc[0])
    assert fc.probabilities["LONG"] > b.probabilities["LONG"]


def test_ml_model_refuses_tiny_training_sets():
    model = MLModel().fit(synthetic_frame(n_events=10))
    assert not model.trained


def test_hybrid_blends_and_reports_agreement():
    frame = synthetic_frame(n_events=400)
    model = HybridModel(0.5).fit(frame)
    row = frame[(frame["type_code"] == "TYPE_A") & (frame["horizon"] == 60)].iloc[0]
    fc = model.forecast("TYPE_A", 60, 10.0, row)
    assert sum(fc.probabilities.values()) == pytest.approx(1.0)
    assert 0 <= model.last_agreement <= 1
    assert agreement({"LONG": 1, "SHORT": 0, "NEUTRAL": 0},
                     {"LONG": 0, "SHORT": 1, "NEUTRAL": 0}) == 0.0


def test_confidence_rises_with_evidence():
    weak = confidence_score(ConfidenceInputs(9, None, None, None, 5, False))
    strong = confidence_score(ConfidenceInputs(200, 0.02, 0.15, 0.9, 1, True))
    assert 0 <= weak < strong <= 100


# ---------------------------------------------------------------- engine
def _seed(db):
    prepare_database(db)
    inst = instrument_id(db, "dukascopy", "XAU/USD")
    rng = np.random.default_rng(3)
    start = NOW - timedelta(days=30)
    price, candles = 2300.0, []
    t = start
    while t < NOW:
        if t.weekday() < 5:
            step = rng.normal(0, 0.3)
            candles.append(Candle(t, price, max(price, price + step) + 0.1,
                                  min(price, price + step) - 0.1, price + step, 1.0))
            price += step
        t += timedelta(minutes=1)
    db.execute("BEGIN")
    insert_candles(db, inst, "1m", candles)
    db.execute("COMMIT")
    # 40 synthetic past CPI releases with measured reactions.
    rng = np.random.default_rng(5)
    for i in range(40):
        day = (NOW - timedelta(days=30 * (i + 2))).date().isoformat()
        eid = store.upsert_event(db, store.EventKey("US_CPI_MOM", day, f"syn-{i}"),
                                 scheduled_at_utc=f"{day}T12:30:00Z", time_source="synthetic",
                                 schedule_provider="newsintel", status="released")
        for h in (5, 15, 30, 60, 120, 240):
            direction = ["LONG", "SHORT", "NEUTRAL"][int(rng.integers(0, 3))]
            move = {"LONG": 4.0, "SHORT": -4.0, "NEUTRAL": 0.1}[direction]
            db.execute(
                "INSERT INTO event_reactions(event_id, horizon_minutes, method_version,"
                " instrument_id, status, start_price, end_price, move_usd, move_pct, max_up_usd,"
                " max_down_usd, range_usd, neutral_band_usd, direction, pre_atr_1h,"
                " computed_at_utc) VALUES (?,?,?,?,'ok',2000,?,?,?,5,-5,8,1,?,8,?)",
                (eid, h, "r1", inst, 2000 + move, move, move / 20, direction, NOW.isoformat()))
    future = store.upsert_event(db, store.EventKey("US_CPI_MOM", "2025-06-05", "2025-05-01"),
                                scheduled_at_utc="2025-06-05T12:30:00Z", time_source="synthetic",
                                schedule_provider="newsintel")
    rare = store.upsert_event(db, store.EventKey("US_JOLTS", "2025-06-03", "2025-04-01"),
                              scheduled_at_utc="2025-06-03T14:00:00Z", time_source="synthetic",
                              schedule_provider="newsintel")
    return future, rare


def test_engine_creates_immutable_predictions_once(db):
    future, rare = _seed(db)
    result = generate_predictions(db, NOW)
    assert len(result.created) == 2
    cpi = db.execute("SELECT * FROM predictions WHERE event_id=?", (future,)).fetchone()
    horizons = db.execute("SELECT * FROM prediction_horizons WHERE prediction_id=?",
                          (cpi["id"],)).fetchall()
    assert len(horizons) == 6 and all(h["status"] == "ok" for h in horizons)
    for h in horizons:
        assert h["p_long"] + h["p_short"] + h["p_neutral"] == pytest.approx(1.0)
        assert 0 <= h["confidence"] <= 100
    explanation = json.loads(cpi["explanation_json"])
    assert explanation["reasons"] and explanation["invalidation"]
    jolts = db.execute("SELECT id FROM predictions WHERE event_id=?", (rare,)).fetchone()
    statuses = {r["status"] for r in db.execute(
        "SELECT status FROM prediction_horizons WHERE prediction_id=?", (jolts["id"],))}
    assert statuses == {"insufficient_data"}       # no JOLTS history: no probabilities
    again = generate_predictions(db, NOW + timedelta(hours=1))
    assert again.created == [] and again.unchanged == 2
    assert registry.active_model(db).label == registry.BASELINE_LABEL


def test_engine_ignores_reactions_not_yet_known(db):
    _seed(db)
    # A reaction whose 4h outcome ends after NOW must not be used.
    eid = store.upsert_event(db, store.EventKey("US_CPI_MOM", "2025-06-02", "late"),
                             scheduled_at_utc="2025-06-02T08:00:00Z", time_source="synthetic",
                             schedule_provider="newsintel", status="released")
    inst = instrument_id(db, "dukascopy", "XAU/USD")
    db.execute(
        "INSERT INTO event_reactions(event_id, horizon_minutes, method_version, instrument_id,"
        " status, move_usd, direction, computed_at_utc) VALUES (?,240,'r1',?,'ok',9,'LONG',?)",
        (eid, inst, NOW.isoformat()))
    from newsintel.stats.dataset import load_reaction_frame
    from newsintel.stats.model import known_before
    frame = known_before(load_reaction_frame(db), pd.Timestamp(NOW))
    assert eid not in set(frame.loc[frame["horizon"] == 240, "event_id"])
