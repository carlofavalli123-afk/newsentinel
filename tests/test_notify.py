"""Notification rules and local settings (SYNTHETIC data only)."""

from __future__ import annotations

from datetime import timedelta

from newsintel.config.settings import file_api_keys, load_settings, save_settings
from newsintel.notify import rules
from newsintel.predict.engine import generate_predictions
from tests.test_predict import NOW, _seed


def test_event_alerts_follow_thresholds_and_never_repeat(db):
    future, _ = _seed(db)        # CPI at 2025-06-05 12:30 UTC
    generate_predictions(db, NOW)
    release = NOW.replace(day=5, hour=12, minute=30)
    assert [n for n in rules.collect(db, release - timedelta(minutes=45))
            if n.kind == "event_alert"] == []
    at_29 = [n for n in rules.collect(db, release - timedelta(minutes=29))
             if n.kind == "event_alert"]
    assert len(at_29) == 1 and at_29[0].key == f"alert:30:{future}"
    assert "1h prediction" in at_29[0].body and "Importance: high" in at_29[0].body
    assert rules.collect(db, release - timedelta(minutes=28)) == []      # no repeat
    at_14 = [n.key for n in rules.collect(db, release - timedelta(minutes=14))]
    assert f"alert:15:{future}" in at_14
    at_4 = [n.key for n in rules.collect(db, release - timedelta(minutes=4))]
    assert at_4 == [f"alert:5:{future}"]


def test_new_and_changed_predictions_are_announced_once(db):
    _seed(db)
    generate_predictions(db, NOW)
    first = rules.collect(db, NOW)
    kinds = sorted(n.kind for n in first)
    assert kinds.count("prediction_new") == 2
    assert rules.collect(db, NOW) == []
    assert db.execute("SELECT COUNT(*) FROM notifications").fetchone()[0] == len(first)


def test_sync_failures_and_mark_read(db):
    _seed(db)
    run = db.execute("INSERT INTO sync_runs(started_at_utc, finished_at_utc, status)"
                     " VALUES ('2025-06-02T08:00:00Z', '2025-06-02T08:05:00Z', 'partial')"
                     ).lastrowid
    db.execute("INSERT INTO sync_unit_results(sync_run_id, unit, status, detail,"
               " finished_at_utc) VALUES (?, 'prices:XAUUSD', 'failed',"
               " 'dukascopy: HTTP 503', '2025-06-02T08:05:00Z')", (run,))
    fresh = rules.collect(db, NOW)
    fail = [n for n in fresh if n.kind == "sync_failed"]
    assert len(fail) == 1 and "503" in fail[0].body
    rules.mark_all_read(db)
    assert db.execute("SELECT COUNT(*) FROM notifications WHERE read_at_utc IS NULL"
                      ).fetchone()[0] == 0


def test_evaluation_note_counts_only_new_evaluations(db):
    from newsintel.learning.evaluation import evaluate_pending
    from newsintel.market.store import instrument_id
    from tests.test_learning import _react
    future, _ = _seed(db)
    generate_predictions(db, NOW)
    _react(db, future, ["LONG"] * 6, instrument_id(db, "dukascopy", "XAU/USD"))
    evaluate_pending(db)
    later = NOW + timedelta(days=5)
    notes = [n for n in rules.collect(db, later) if n.kind == "evaluation"]
    assert len(notes) == 1 and "6 prediction horizons evaluated" in notes[0].body
    assert [n for n in rules.collect(db, later) if n.kind == "evaluation"] == []


def test_settings_round_trip_keeps_keys_local(tmp_path, monkeypatch):
    monkeypatch.delenv("NEWSINTEL_FRED_API_KEY", raising=False)
    save_settings(tmp_path, file_api_keys={"fred": "abc123", "bls": ""}, backup_keep=7,
                  notifications_enabled=False, alert_minutes=(15, 5), refresh_minutes=0)
    s = load_settings(tmp_path)
    assert s.api_key("fred") == "abc123" and s.api_key("bls") is None
    assert s.backup_keep == 7 and not s.notifications_enabled
    assert s.alert_minutes == (15, 5) and s.refresh_minutes == 0
    assert "abc123" not in repr(s)
    monkeypatch.setenv("NEWSINTEL_FRED_API_KEY", "from-env")
    assert load_settings(tmp_path).api_key("fred") == "from-env"
    assert file_api_keys(tmp_path) == {"fred": "abc123"}       # env keys are not written
