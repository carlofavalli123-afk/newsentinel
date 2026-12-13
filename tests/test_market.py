"""Indicators and market context. All price series here are SYNTHETIC."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from newsintel.market import indicators as ind
from newsintel.market.bars import load_bars, resample
from newsintel.market.context import build_context, yield_known_at
from newsintel.market.store import insert_candles, insert_daily_values, instrument_id
from newsintel.providers.dukascopy import Candle
from newsintel.sync.pipeline import prepare_database


def frame(closes, spread=1.0):
    idx = pd.date_range("2025-01-01", periods=len(closes), freq="1h", tz="UTC")
    c = pd.Series(closes, index=idx, dtype=float)
    return pd.DataFrame({"open": c.shift(1).fillna(c.iloc[0]), "high": c + spread,
                         "low": c - spread, "close": c, "volume": 1.0})


def test_atr_constant_range():
    bars = frame([100.0] * 30, spread=2.0)       # every bar has range 4
    assert ind.atr(bars, 14).iloc[-1] == pytest.approx(4.0)
    assert ind.atr(bars, 14).iloc[:13].isna().all()


def test_rsi_extremes_and_known_value():
    rising = pd.Series(np.arange(1.0, 40.0))
    assert ind.rsi(rising, 14).iloc[-1] == 100.0
    # Alternating +1/-1 moves: RSI stays near 50, just under after a down move and just
    # over after an up move (Wilder smoothing weights the latest move).
    alt = pd.Series(np.cumsum([1.0, -1.0] * 20) + 100)
    r = ind.rsi(alt, 14)
    assert 45 < r.iloc[-1] < 50 < r.iloc[-2] < 55


def test_sma_needs_full_window():
    s = pd.Series([1.0, 2.0, 3.0])
    assert ind.sma(s, 3).iloc[-1] == 2.0 and pd.isna(ind.sma(s, 4).iloc[-1])


def test_swing_points_ignore_unconfirmed_bars():
    closes = [1, 2, 3, 10, 3, 2, 1, 2, 3, 4, 5, 20]   # last bar is a new high, unconfirmed
    highs, _ = ind.swing_points(frame(closes, 0.5), width=3)
    assert len(highs) == 1 and highs.iloc[0] == 10.5


def test_market_structure():
    t = pd.date_range("2025-01-01", periods=2, freq="D")
    up = ind.market_structure(pd.Series([10.0, 12.0], t), pd.Series([5.0, 6.0], t))
    down = ind.market_structure(pd.Series([12.0, 10.0], t), pd.Series([6.0, 5.0], t))
    assert (up, down) == ("uptrend", "downtrend")
    assert ind.market_structure(pd.Series([1.0], t[:1]), pd.Series([1.0], t[:1])) == "unknown"


# ---------------------------------------------------------------- database-backed context
def _seed_gold(db, start: datetime, minutes: int, base=2000.0):
    prepare_database(db)
    inst = instrument_id(db, "dukascopy", "XAU/USD")
    rng = np.random.default_rng(7)
    price = base
    candles = []
    for i in range(minutes):
        t = start + timedelta(minutes=i)
        if t.weekday() >= 5:
            continue
        step = rng.normal(0, 0.3)
        o, c = price, price + step
        candles.append(Candle(t, o, max(o, c) + 0.1, min(o, c) - 0.1, c, 1.0))
        price = c
    db.execute("BEGIN")
    insert_candles(db, inst, "1m", candles)
    db.execute("COMMIT")
    return inst


def test_load_bars_excludes_future_and_incomplete(db):
    start = datetime(2025, 3, 3, tzinfo=UTC)          # a Monday
    inst = _seed_gold(db, start, 600)
    cutoff = start + timedelta(hours=5, seconds=30)
    bars = load_bars(db, inst, "1m", start, cutoff)
    assert bars.index[-1] == pd.Timestamp(start + timedelta(hours=4, minutes=59))
    h1 = resample(bars, "1h", cutoff)
    assert len(h1) == 5                               # the 5th hour is complete at 05:00


def test_resample_never_fills_gaps():
    idx = pd.to_datetime(["2025-01-06T00:00:00Z", "2025-01-06T02:00:00Z"])
    bars = pd.DataFrame({"open": [1.0, 2.0], "high": [1.0, 2.0], "low": [1.0, 2.0],
                         "close": [1.0, 2.0], "volume": [1.0, 1.0]}, index=idx)
    assert len(resample(bars, "1h")) == 2


def test_context_reports_limitations_and_uses_cutoff(db):
    start = datetime(2025, 3, 3, tzinfo=UTC)
    _seed_gold(db, start, 60 * 24 * 12)               # 12 days of synthetic minutes
    cutoff = start + timedelta(days=9, hours=13, minutes=30)
    ctx = build_context(db, cutoff)
    assert ctx.price is not None and ctx.price_time_utc <= ctx.as_of_utc
    assert ctx.atr_1h and ctx.atr_1h > 0 and 0 <= ctx.rsi_1h <= 100
    assert ctx.sma_200_1d is None
    assert any("SMA 200" in item for item in ctx.limitations)
    assert any("Dollar index" in item for item in ctx.limitations)
    later = build_context(db, cutoff + timedelta(hours=2))
    assert later.price != ctx.price                   # newer data only appears later


def test_context_without_data(db):
    prepare_database(db)
    ctx = build_context(db, datetime(2025, 3, 3, tzinfo=UTC))
    assert ctx.price is None and ctx.limitations


def test_yield_publication_rule():
    friday = pd.Timestamp("2025-03-07T00:00:00Z")
    assert yield_known_at(friday) == pd.Timestamp("2025-03-10T21:30:00Z")   # Monday


def test_yields_not_used_before_publication(db):
    prepare_database(db)
    inst = instrument_id(db, "fred", "DGS10")
    db.execute("BEGIN")
    insert_daily_values(db, inst, [("2025-03-06", 4.30), ("2025-03-07", 4.35)])
    db.execute("COMMIT")
    _seed_gold(db, datetime(2025, 3, 3, tzinfo=UTC), 60 * 24 * 8)
    monday_morning = datetime(2025, 3, 10, 13, 30, tzinfo=UTC)
    assert build_context(db, monday_morning).ust10y == 4.30   # Friday's not published yet
    assert build_context(db, datetime(2025, 3, 10, 22, 0, tzinfo=UTC)).ust10y == 4.35
