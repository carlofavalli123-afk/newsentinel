"""Contrarian detector, correlation engine and leaderboard (SYNTHETIC data only)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from newsintel.calendar import store
from newsintel.intel import _stats, contrarian, correlation, leaderboard
from newsintel.market.context import MarketContext
from newsintel.market.store import insert_candles, insert_daily_values, instrument_id
from newsintel.providers.dukascopy import Candle
from newsintel.sync.pipeline import prepare_database


def test_wilson_lower_penalises_small_samples():
    assert _stats.wilson_lower(9, 10) < _stats.wilson_lower(85, 100)
    assert _stats.wilson_lower(0, 0) is None
    assert _stats.z_one_proportion(50, 100) == pytest.approx(0.0)


# ---------------------------------------------------------------- contrarian
def _rows(n, rng, surprise_follows_theory, run_reverses=False):
    """Synthetic 60-minute reactions of one event type (theory sign -1)."""
    rows = []
    for i in range(n):
        surprise = rng.choice([-0.1, 0.1])
        theory_dir = "LONG" if surprise * -1 > 0 else "SHORT"
        other = "SHORT" if theory_dir == "LONG" else "LONG"
        follows = rng.random() < (0.75 if surprise_follows_theory else 0.2)
        trend = rng.normal(0, 1)
        direction = theory_dir if follows else other
        if run_reverses and trend > 0.8:
            direction = "SHORT"
        rows.append(dict(event_id=i, type_code="US_CPI_MOM", horizon=60, surprise=surprise,
                         direction=direction, pre_trend_5d_pct=trend))
    return pd.DataFrame(rows)


def _ctx(**kw):
    return MarketContext(as_of_utc="2025-06-02T09:00:00Z", **kw)


def test_contrarian_needs_history_and_a_second_signal():
    rng = np.random.default_rng(1)
    frame = _rows(80, rng, surprise_follows_theory=False)
    against = _ctx(dxy_change_5d_pct=1.2, change_5d_pct=0.0)   # rising dollar vs LONG call
    res = contrarian.detect(frame, "US_CPI_MOM", -1, against,
                            {"LONG": 0.6, "SHORT": 0.3, "NEUTRAL": 0.1})
    assert res.signal and res.pattern == "contrarian reaction"
    theory = next(e for e in res.evidence if e.check == "theory")
    assert theory.supports_contrarian and theory.n >= 20 and theory.statistic < -2
    # The same history but nothing else pointing the same way: no conclusion.
    calm = contrarian.detect(frame, "US_CPI_MOM", -1, _ctx(change_5d_pct=0.0),
                             {"LONG": 0.6, "SHORT": 0.3, "NEUTRAL": 0.1})
    assert not calm.signal and "no conclusion" in calm.conclusion


def test_context_warnings_alone_never_conclude():
    rng = np.random.default_rng(2)
    frame = _rows(80, rng, surprise_follows_theory=True)
    res = contrarian.detect(frame, "US_CPI_MOM", -1,
                            _ctx(dxy_change_5d_pct=1.5, ust10y_change_5d_bp=25, rsi_1d=80,
                                 trend="bearish", change_5d_pct=0.0),
                            {"LONG": 0.6, "SHORT": 0.3, "NEUTRAL": 0.1})
    assert not res.signal
    assert sum(e.supports_contrarian for e in res.evidence) >= 3


def test_small_samples_are_reported_not_used():
    rng = np.random.default_rng(3)
    res = contrarian.detect(_rows(10, rng, False), "US_CPI_MOM", -1,
                            _ctx(dxy_change_5d_pct=1.0, change_5d_pct=2.0),
                            {"LONG": 0.6, "SHORT": 0.3, "NEUTRAL": 0.1})
    assert not res.signal
    assert any("only" in e.finding for e in res.evidence if e.historical)


def test_buy_the_rumour_sell_the_news():
    rng = np.random.default_rng(4)
    frame = _rows(300, rng, surprise_follows_theory=True, run_reverses=True)
    res = contrarian.detect(frame, "US_CPI_MOM", -1,
                            _ctx(change_5d_pct=2.5, trend="bearish"),
                            {"LONG": 0.6, "SHORT": 0.3, "NEUTRAL": 0.1})
    run = next(e for e in res.evidence if e.check == "priced_in")
    assert run.supports_contrarian
    assert res.pattern == "buy the rumour, sell the news"


# ---------------------------------------------------------------- correlation
def _release(db, code, when, value, previous):
    day = when.date().isoformat()
    eid = store.upsert_event(db, store.EventKey(code, day, f"{code}-{day}"),
                             scheduled_at_utc=when.strftime("%Y-%m-%dT%H:%M:%SZ"),
                             time_source="synthetic", schedule_provider="newsintel",
                             status="released")
    store.add_observation(db, eid, "actual", value, "final", "newsintel", vintage_date=day,
                          source_ref="synthetic")
    store.add_observation(db, eid, "previous", previous, "final", "newsintel",
                          vintage_date=day, source_ref="synthetic")
    return eid


def test_macro_relationship_reports_association_with_n(db):
    prepare_database(db)
    rng = np.random.default_rng(5)
    t = datetime(2018, 1, 10, 13, 30, tzinfo=UTC)
    rate = 2.0
    for _ in range(30):
        cpi_change = float(rng.normal(0, 0.2))
        _release(db, "US_CPI_MOM", t, 0.3 + cpi_change, 0.3)
        new_rate = rate + (0.25 if cpi_change > 0 else -0.25)
        _release(db, "US_FOMC_RATE", t + timedelta(days=14), new_rate, rate)
        rate = new_rate
        t += timedelta(days=42)
    rel = correlation.macro_relationship(db, "US_CPI_MOM", "US_FOMC_RATE", "CPI and Fed")
    assert rel.n == 30 and rel.spearman > 0.5 and "positive" in rel.finding
    assert "does not show" in rel.caveat
    few = correlation.macro_relationship(db, "US_PCE_MOM", "US_FOMC_RATE", "PCE")
    assert few.spearman is None


def test_market_correlation_needs_enough_days(db):
    prepare_database(db)
    gold, dxy = instrument_id(db, "dukascopy", "XAU/USD"), instrument_id(
        db, "dukascopy", "DOLLAR.IDX/USD")
    rng = np.random.default_rng(6)
    start = datetime(2024, 1, 1, tzinfo=UTC)
    g, d = 2000.0, 100.0
    gc, dc = [], []
    for i in range(120):
        day = start + timedelta(days=i)
        r = rng.normal(0, 0.01)
        g *= 1 + r
        d *= 1 - r * 0.5 + rng.normal(0, 0.001)
        gc.append(Candle(day + timedelta(hours=20), g, g, g, g, 1.0))
        dc.append(Candle(day + timedelta(hours=20), d, d, d, d, 1.0))
    db.execute("BEGIN")
    insert_candles(db, gold, "1m", gc)
    insert_candles(db, dxy, "1m", dc)
    insert_daily_values(db, instrument_id(db, "fred", "DGS10"),
                        [((start + timedelta(days=i)).date().isoformat(), 4.0) for i in range(5)])
    db.execute("COMMIT")
    out = correlation.market_correlations(db, start, start + timedelta(days=200))
    by = {m.pair: m for m in out}
    assert by["Gold vs dollar index"].full_period < -0.8
    assert by["Gold vs dollar index"].n_days >= 100
    assert by["Gold vs 10-year yield"].full_period is None     # only 5 days of yields


# ---------------------------------------------------------------- leaderboard
def _evaluated(n, type_code, model, hit_rate, rng, horizon=60):
    rows = []
    for _ in range(n):
        outcome = rng.choice(["LONG", "SHORT"])
        hit = rng.random() < hit_rate
        pred = outcome if hit else ("SHORT" if outcome == "LONG" else "LONG")
        p = {"LONG": 0.2, "SHORT": 0.2, "NEUTRAL": 0.0}
        p[pred] = 0.8
        rows.append(dict(horizon=horizon, outcome=outcome, status="ok", p_long=p["LONG"],
                         p_short=p["SHORT"], p_neutral=p["NEUTRAL"], confidence=50.0,
                         model_label=model, type_code=type_code,
                         release_utc=pd.Timestamp("2025-03-01", tz="UTC")))
    return rows


def test_leaderboard_ranks_only_sufficient_groups():
    rng = np.random.default_rng(7)
    frame = pd.DataFrame(_evaluated(100, "US_CPI_MOM", "stat-v1", 0.7, rng)
                         + _evaluated(60, "US_NFP", "stat-v1", 0.5, rng)
                         + _evaluated(5, "US_JOLTS", "stat-v1", 1.0, rng))
    boards = leaderboard.leaderboard(frame)
    events = boards["event_type"]
    assert [e.key for e in events.ranked] == ["US_CPI_MOM", "US_NFP"]
    assert [e.key for e in events.insufficient] == ["US_JOLTS"]   # 100% on 5 is not ranked
    assert events.worst[0].key == "US_NFP"
    assert {e.key for e in boards["category"].ranked} == {"inflation", "employment"}
    only_cpi = leaderboard.leaderboard(frame, type_codes=["US_CPI_MOM"])["model"]
    assert only_cpi.ranked[0].n == 100
    later = leaderboard.leaderboard(frame, start=pd.Timestamp("2026-01-01", tz="UTC"))
    assert later["horizon"].ranked == []
