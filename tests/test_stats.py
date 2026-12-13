"""Reactions, statistics, metrics and walk-forward backtesting (SYNTHETIC data)."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from newsintel.backtest.walkforward import walk_forward
from newsintel.stats.metrics import evaluate
from newsintel.stats.model import MIN_SAMPLE, StatisticalModel, horizon_stats, known_before
from newsintel.stats.reactions import HORIZONS, classify, measure, neutral_band

RELEASE = datetime(2025, 3, 7, 13, 30, tzinfo=UTC)


def minute_bars(prices, start):
    idx = pd.date_range(start, periods=len(prices), freq="1min", tz="UTC")
    p = pd.Series(prices, index=idx, dtype=float)
    return pd.DataFrame({"open": p, "high": p + 0.2, "low": p - 0.2, "close": p, "volume": 1.0})


def test_measure_reaction_at_every_horizon():
    start = RELEASE - timedelta(minutes=30)
    prices = [2000.0] * 30 + [2000.0 + i * 0.1 for i in range(1, 260)]   # steady rally
    reactions = {r.horizon_minutes: r for r in measure(minute_bars(prices, start), RELEASE, 10.0)}
    assert set(reactions) == set(HORIZONS)
    r60 = reactions[60]
    assert r60.status == "ok" and r60.start_price == 2000.0
    assert r60.move_usd == pytest.approx(6.0)
    assert r60.direction == "LONG"
    assert reactions[5].direction == "NEUTRAL"   # 0.5 USD is inside the 5-minute band


def test_measure_reports_missing_prices():
    start = RELEASE - timedelta(minutes=30)
    bars = minute_bars([2000.0] * 40, start)          # data stops 10 minutes after release
    reactions = {r.horizon_minutes: r for r in measure(bars, RELEASE, 10.0)}
    assert reactions[5].status == "ok"
    assert reactions[60].status == "missing_prices" and reactions[60].move_usd is None


def test_neutral_band_scales_with_horizon_and_atr():
    assert neutral_band(10, 60) == pytest.approx(2.5)
    assert neutral_band(10, 240) == pytest.approx(5.0)
    assert classify(2.4, 2.5) == "NEUTRAL" and classify(-3, 2.5) == "SHORT"


def test_metrics_perfect_and_uniform():
    perfect = evaluate([{"LONG": 1.0, "SHORT": 0.0, "NEUTRAL": 0.0}] * 4, ["LONG"] * 4)
    assert perfect.accuracy == 1.0 and perfect.brier == 0.0
    uniform = evaluate([{"LONG": 1 / 3, "SHORT": 1 / 3, "NEUTRAL": 1 / 3}] * 3,
                       ["LONG", "SHORT", "NEUTRAL"])
    assert uniform.log_loss == pytest.approx(math.log(3))
    assert uniform.brier == pytest.approx(2 / 3)
    assert sum(b.count for b in uniform.calibration) == 3


def synthetic_frame(n_events=120, long_rate=0.7, seed=1):
    """Two synthetic event types; TYPE_A rallies 70% of the time, TYPE_B is a coin flip."""
    rng = np.random.default_rng(seed)
    rows = []
    t0 = pd.Timestamp("2018-01-05T13:30:00Z")
    for i in range(n_events):
        code = "TYPE_A" if i % 2 == 0 else "TYPE_B"
        rate = long_rate if code == "TYPE_A" else 0.45
        t = t0 + pd.Timedelta(days=7 * i)
        for h in (5, 15, 30, 60, 120, 240):
            u = rng.random()
            direction = "LONG" if u < rate else ("SHORT" if u < rate + 0.4 * (1 - rate) else "NEUTRAL")
            move = {"LONG": 5.0, "SHORT": -5.0, "NEUTRAL": 0.2}[direction]
            rows.append(dict(event_id=i, type_code=code, release_utc=t, horizon=h,
                             direction=direction, move_usd=move, move_pct=move / 20,
                             range_usd=8.0, max_up_usd=6.0, max_down_usd=-6.0, band=1.0,
                             pre_atr_1h=10.0, known_at=t + pd.Timedelta(minutes=h)))
    return pd.DataFrame(rows)


def test_model_gates_small_samples():
    frame = synthetic_frame(n_events=2 * (MIN_SAMPLE - 1))
    fc = StatisticalModel().fit(frame).forecast("TYPE_A", 60)
    assert fc.probabilities is None and "at least" in fc.insufficient_reason


def test_model_probabilities_sum_to_one_and_shrink():
    frame = synthetic_frame()
    model = StatisticalModel().fit(frame)
    fc = model.forecast("TYPE_A", 60, current_atr_1h=20.0)
    assert sum(fc.probabilities.values()) == pytest.approx(1.0, abs=1e-12)
    raw = horizon_stats(frame, "TYPE_A", 60).counts["LONG"] / fc.sample_size
    pooled = model.priors[60]["LONG"]
    assert min(raw, pooled) <= fc.probabilities["LONG"] <= max(raw, pooled)
    assert fc.expected_abs_move_usd == pytest.approx(
        horizon_stats(frame, "TYPE_A", 60).mean_abs_move_atr * 20.0)


def test_known_before_excludes_unfinished_horizons():
    frame = synthetic_frame(4)
    t = frame["release_utc"].iloc[-1] + pd.Timedelta(minutes=60)
    visible = known_before(frame, t)
    last = visible[visible["event_id"] == frame["event_id"].max()]
    assert set(last["horizon"]) == {5, 15, 30, 60}


def test_walk_forward_never_trains_on_the_future():
    frame = synthetic_frame()
    used = []   # latest outcome time in the training data behind each forecast

    class Spy(StatisticalModel):
        def fit(self, train):
            self.latest = train["known_at"].max()
            return super().fit(train)

        def forecast(self, *args, **kwargs):
            used.append(self.latest)
            return super().forecast(*args, **kwargs)

    result = walk_forward(frame, Spy, min_train_rows=30)
    assert result.rows and len(used) == len(result.rows)
    for latest, row in zip(used, result.rows, strict=True):
        assert latest <= row.release_utc


def test_walk_forward_finds_the_edge():
    result = walk_forward(synthetic_frame(n_events=300), StatisticalModel, min_train_rows=60)
    a = result.report(horizon=60, type_code="TYPE_A")
    assert a.n > 50
    assert a.per_class["LONG"].precision > 0.55
