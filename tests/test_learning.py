"""Evaluation, performance reports and retraining assessment (SYNTHETIC data only)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from newsintel.backtest.walkforward import BacktestResult, BacktestRow
from newsintel.calendar import store
from newsintel.learning import performance, registry, retrain
from newsintel.learning.evaluation import evaluate_pending, pending_evaluations
from newsintel.market.store import instrument_id
from newsintel.predict.engine import generate_predictions
from newsintel.sync.pipeline import prepare_database
from tests.test_predict import NOW, _seed

HORIZONS = (5, 15, 30, 60, 120, 240)


def _react(db, event_id, directions, inst):
    for h, direction in zip(HORIZONS, directions, strict=True):
        move = {"LONG": 4.0, "SHORT": -4.0, "NEUTRAL": 0.1}[direction]
        db.execute(
            "INSERT INTO event_reactions(event_id, horizon_minutes, method_version,"
            " instrument_id, status, start_price, end_price, move_usd, move_pct, max_up_usd,"
            " max_down_usd, range_usd, neutral_band_usd, direction, pre_atr_1h,"
            " computed_at_utc) VALUES (?,?,?,?,'ok',2000,?,?,?,5,-3,8,1,?,8,?)",
            (event_id, h, "r1", inst, 2000 + move, move, move / 20, direction,
             NOW.isoformat()))


# ---------------------------------------------------------------- evaluation
def test_predictions_are_evaluated_once_without_touching_them(db):
    future, rare = _seed(db)
    generate_predictions(db, NOW)
    before = [tuple(r) for r in db.execute("SELECT * FROM predictions ORDER BY id")]
    assert pending_evaluations(db) == 0          # nothing measured yet
    inst = instrument_id(db, "dukascopy", "XAU/USD")
    _react(db, future, ["LONG"] * 6, inst)
    _react(db, rare, ["SHORT"] * 6, inst)
    assert pending_evaluations(db) == 12
    evaluated = evaluate_pending(db)
    assert len(evaluated) == 2
    rows = db.execute("SELECT e.*, p.event_id FROM evaluations e JOIN predictions p "
                      "ON p.id = e.prediction_id").fetchall()
    assert len(rows) == 12
    cpi = [r for r in rows if r["event_id"] == future]
    jolts = [r for r in rows if r["event_id"] == rare]
    assert all(r["hit"] in (0, 1) and r["actual_direction"] == "LONG" for r in cpi)
    assert all(r["hit"] is None for r in jolts)      # insufficient data is never scored
    assert evaluate_pending(db) == [] and pending_evaluations(db) == 0
    assert [tuple(r) for r in db.execute("SELECT * FROM predictions ORDER BY id")] == before


def test_live_report_groups_and_counts(db):
    future, rare = _seed(db)
    generate_predictions(db, NOW)
    inst = instrument_id(db, "dukascopy", "XAU/USD")
    _react(db, future, ["LONG", "LONG", "SHORT", "NEUTRAL", "LONG", "LONG"], inst)
    _react(db, rare, ["SHORT"] * 6, inst)
    evaluate_pending(db)
    report = performance.refresh_live_snapshot(db)
    assert report["overall"]["n"] == 6
    assert report["overall"]["insufficient_data"] == 6
    assert set(report["by_horizon"]) == {str(h) for h in HORIZONS}
    assert set(report["by_event_type"]) == {"US_CPI_MOM", "US_JOLTS"}
    assert report["by_model"].keys() == {registry.BASELINE_LABEL}
    assert report["by_month"].keys() == {"2025-06"}
    assert report["overall"]["brier_skill"] is None     # too few for a skill score
    performance.refresh_live_snapshot(db)                # nothing new: no second snapshot
    assert db.execute("SELECT COUNT(*) FROM performance_snapshots").fetchone()[0] == 1
    with pytest.raises(Exception, match="append-only"):
        db.execute("UPDATE performance_snapshots SET scope='backtest'")


def test_volatility_regime_terciles():
    atr = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0, 6.0, None])
    regimes = performance.volatility_regime(atr)
    assert list(regimes) == ["low", "low", "normal", "normal", "high", "high", "unknown"]


def test_brier_skill_against_base_rates():
    outcomes = ["LONG"] * 15 + ["SHORT"] * 10
    perfect = [{"LONG": float(o == "LONG"), "SHORT": float(o == "SHORT"), "NEUTRAL": 0.0}
               for o in outcomes]
    base = [{"LONG": 0.6, "SHORT": 0.4, "NEUTRAL": 0.0}] * 25
    assert performance.brier_skill(perfect, outcomes) == pytest.approx(1.0)
    assert performance.brier_skill(base, outcomes) == pytest.approx(0.0)


def test_horizon_performance_prefers_large_live_samples(db):
    prepare_database(db)
    active = registry.ensure_baseline(db)
    performance.save_snapshot(db, "backtest", {"by_horizon": {
        "60": {"n": 500, "calibration_error": 0.05, "brier_skill": 0.02}}},
        model_version_id=active.id)
    performance.save_snapshot(db, "live", {"by_horizon": {
        "60": {"n": 10, "calibration_error": 0.30, "brier_skill": -0.2},
        "5": {"n": 40, "calibration_error": 0.10, "brier_skill": 0.01}}})
    perf = performance.horizon_performance(db, active.id)
    assert perf[60].calibration_error == 0.05          # live sample too small
    assert perf[5].calibration_error == 0.10
    assert 15 not in perf


# ---------------------------------------------------------------- paired comparison
def _result(name, probs_by_event):
    res = BacktestResult(name)
    for e, p in probs_by_event.items():
        res.rows.append(BacktestRow(e, "X", pd.Timestamp("2020-01-01", tz="UTC"), 60, 50, p,
                                    "LONG"))
    return res


def test_compare_requires_size_and_significance():
    rng = np.random.default_rng(0)
    events = range(250)
    active = _result("a", {e: {"LONG": 0.4, "SHORT": 0.3, "NEUTRAL": 0.3} for e in events})
    better = _result("b", {e: {"LONG": 0.5 + rng.uniform(-0.05, 0.05), "SHORT": 0.25,
                               "NEUTRAL": 0.25 - rng.uniform(-0.05, 0.05)} for e in events})
    same = _result("c", {e: {"LONG": 0.4 + rng.uniform(-0.05, 0.05), "SHORT": 0.3,
                             "NEUTRAL": 0.3 - rng.uniform(-0.05, 0.05)} for e in events})
    assert retrain.compare(active, better, "b").promote
    assert not retrain.compare(active, same, "c").promote
    small = _result("d", {e: {"LONG": 0.6, "SHORT": 0.2, "NEUTRAL": 0.2} for e in range(50)})
    verdict = retrain.compare(active, small, "d")
    assert not verdict.promote and "paired events" in verdict.reason


# ---------------------------------------------------------------- assessment
def _history(db, n_events=230):
    prepare_database(db)
    inst = instrument_id(db, "dukascopy", "XAU/USD")
    rng = np.random.default_rng(11)
    start = datetime(2021, 7, 1, 13, 30, tzinfo=UTC)
    for i in range(n_events):
        code = "US_CPI_MOM" if i % 2 == 0 else "US_NFP"
        t = start + timedelta(days=3 * i)
        eid = store.upsert_event(db, store.EventKey(code, t.date().isoformat(), f"h-{i}"),
                                 scheduled_at_utc=t.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                 time_source="synthetic", schedule_provider="newsintel",
                                 status="released")
        rate = 0.7 if code == "US_CPI_MOM" else 0.4
        dirs = ["LONG" if rng.random() < rate else ("SHORT" if rng.random() < 0.6 else "NEUTRAL")
                for _ in HORIZONS]
        _react(db, eid, dirs, inst)


def test_assessment_records_everything_and_keeps_one_active_model(db):
    _history(db)
    now = datetime(2023, 6, 1, tzinfo=UTC)
    result = retrain.assess(db, now)
    assert result.ran and result.dataset_label
    runs = db.execute("SELECT * FROM training_runs").fetchall()
    assert len(runs) == 2                                  # every candidate but the active one
    assert {r["outcome"] for r in runs} <= {"promoted", "rejected"}
    for r in runs:
        report = json.loads(r["report_json"])
        assert report["comparison"]["n_events"] >= 1 and r["log_text"]
    assert db.execute("SELECT COUNT(*) FROM model_versions WHERE status='active'"
                      ).fetchone()[0] == 1
    assert db.execute("SELECT COUNT(*) FROM dataset_versions").fetchone()[0] == 1
    assert performance.latest_snapshot(db, "backtest", registry.active_model(db).id)
    due, _ = retrain.is_due(db, now)
    assert not due                                         # nothing new since the assessment


def test_promotion_and_rollback(db, monkeypatch):
    _history(db)
    real = retrain.compare

    def favour_hybrid(active, candidate, label):
        verdict = real(active, candidate, label)
        if label.startswith("hybrid-w0.3"):
            verdict.promote, verdict.t_stat, verdict.reason = True, 9.9, "forced for test"
        return verdict

    monkeypatch.setattr(retrain, "compare", favour_hybrid)
    result = retrain.assess(db, datetime(2023, 6, 1, tzinfo=UTC))
    assert result.promoted and result.promoted.startswith("hybrid-w0.3")
    assert registry.active_model(db).kind == "hybrid"
    assert registry.get_model(db, registry.BASELINE_LABEL).status == "retired"
    registry.rollback(db)
    assert registry.active_model(db).label == registry.BASELINE_LABEL


def test_assessment_waits_for_enough_history(db):
    _history(db, n_events=40)
    result = retrain.assess(db, datetime(2023, 6, 1, tzinfo=UTC))
    assert not result.ran and "measured events" in result.reason
    assert db.execute("SELECT COUNT(*) FROM training_runs").fetchone()[0] == 0
