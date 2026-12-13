"""Market context as of a moment in time, using only data available at that moment.

Every field is either computed from stored bars or left as None with the reason added to
``limitations``. Nothing is estimated to fill a gap.
"""

from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from newsintel.market import indicators as ind
from newsintel.market.bars import load_bars, resample
from newsintel.market.store import instrument_id
from newsintel.timeutil import to_utc_iso

GOLD = ("dukascopy", "XAU/USD")
DXY = ("dukascopy", "DOLLAR.IDX/USD")
IEF = ("dukascopy", "IEF.US/USD")
UST2Y = ("fred", "DGS2")
UST10Y = ("fred", "DGS10")
STALE_AFTER = timedelta(hours=72)   # covers weekends; older data is reported as stale


@dataclass
class MarketContext:
    as_of_utc: str
    price: float | None = None
    price_time_utc: str | None = None
    data_lag_minutes: float | None = None
    change_1h_pct: float | None = None
    change_4h_pct: float | None = None
    change_1d_pct: float | None = None
    change_5d_pct: float | None = None
    atr_1h: float | None = None
    atr_1d: float | None = None
    rsi_1h: float | None = None
    rsi_1d: float | None = None
    ema_50_1h: float | None = None
    ema_200_1h: float | None = None
    sma_20_1d: float | None = None
    sma_50_1d: float | None = None
    sma_200_1d: float | None = None
    trend: str = "unknown"
    structure_1h: str = "unknown"
    realized_vol_1d_pct: float | None = None
    volatility_regime: str = "unknown"
    high_1d: float | None = None
    low_1d: float | None = None
    high_5d: float | None = None
    low_5d: float | None = None
    high_20d: float | None = None
    low_20d: float | None = None
    support: list[float] = field(default_factory=list)
    resistance: list[float] = field(default_factory=list)
    volume_note: str = "Dukascopy tick volume (provider liquidity, not market volume)"
    dxy: float | None = None
    dxy_change_1d_pct: float | None = None
    dxy_change_5d_pct: float | None = None
    ust2y: float | None = None
    ust10y: float | None = None
    ust2y_change_5d_bp: float | None = None
    ust10y_change_5d_bp: float | None = None
    corr_gold_dxy_1h_20d: float | None = None
    corr_gold_ief_1h_20d: float | None = None
    corr_gold_10y_1d_60d: float | None = None
    limitations: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def _pct(a: float, b: float) -> float:
    return (a / b - 1.0) * 100.0


def _last(series: pd.Series) -> float | None:
    s = series.dropna()
    return None if s.empty else float(s.iloc[-1])


def _bars(conn, key, cutoff: datetime, days: int) -> pd.DataFrame:
    try:
        inst = instrument_id(conn, *key)
    except KeyError:
        return pd.DataFrame()
    return load_bars(conn, inst, "1m", cutoff - timedelta(days=days), cutoff)


def _daily_values(conn, key, cutoff: datetime, days: int) -> pd.Series:
    try:
        inst = instrument_id(conn, *key)
    except KeyError:
        return pd.Series(dtype=float)
    # FRED publishes the daily yield for day D on the next business day (H.15, around
    # 16:15 ET), so day D is used only from 21:30 UTC of the next weekday.
    frame = load_bars(conn, inst, "1d", cutoff - timedelta(days=days), cutoff)
    if frame.empty:
        return pd.Series(dtype=float)
    known = [yield_known_at(t) <= pd.Timestamp(cutoff) for t in frame.index]
    return frame.loc[known, "close"]


def yield_known_at(day: pd.Timestamp) -> pd.Timestamp:
    nxt = day.normalize() + pd.Timedelta(days=1)
    while nxt.weekday() >= 5:
        nxt += pd.Timedelta(days=1)
    return nxt + pd.Timedelta(hours=21, minutes=30)


def build_context(conn: sqlite3.Connection, cutoff: datetime) -> MarketContext:
    ctx = MarketContext(as_of_utc=to_utc_iso(cutoff))
    gold = _bars(conn, GOLD, cutoff, 400)
    if gold.empty:
        ctx.limitations.append("No XAUUSD bars available before this time")
        return ctx

    last_time = gold.index[-1] + pd.Timedelta(minutes=1)
    lag = (pd.Timestamp(cutoff) - last_time).total_seconds() / 60
    ctx.price = float(gold["close"].iloc[-1])
    ctx.price_time_utc = to_utc_iso(last_time.to_pydatetime())
    ctx.data_lag_minutes = round(lag, 1)
    if timedelta(minutes=lag) > STALE_AFTER:
        ctx.limitations.append(f"Latest XAUUSD bar is {lag / 60:.0f} hours old")

    h1 = resample(gold, "1h", cutoff)
    d1 = resample(gold, "1d", cutoff)
    price = ctx.price

    def change(frame: pd.DataFrame, n: int) -> float | None:
        if len(frame) <= n:
            return None
        return round(_pct(price, float(frame["close"].iloc[-1 - n])), 3)

    ctx.change_1h_pct = change(h1, 1)
    ctx.change_4h_pct = change(h1, 4)
    ctx.change_1d_pct = change(d1, 1)
    ctx.change_5d_pct = change(d1, 5)

    ctx.atr_1h = _last(ind.atr(h1)) if len(h1) else None
    ctx.atr_1d = _last(ind.atr(d1)) if len(d1) else None
    ctx.rsi_1h = _last(ind.rsi(h1["close"])) if len(h1) else None
    ctx.rsi_1d = _last(ind.rsi(d1["close"])) if len(d1) else None
    ctx.ema_50_1h = _last(ind.ema(h1["close"], 50)) if len(h1) else None
    ctx.ema_200_1h = _last(ind.ema(h1["close"], 200)) if len(h1) else None
    for period in (20, 50, 200):
        value = _last(ind.sma(d1["close"], period)) if len(d1) else None
        setattr(ctx, f"sma_{period}_1d", value)
        if value is None:
            ctx.limitations.append(f"Fewer than {period} daily bars: SMA {period} unavailable")

    if ctx.sma_50_1d is not None and ctx.sma_200_1d is not None:
        if price > ctx.sma_50_1d > ctx.sma_200_1d:
            ctx.trend = "bullish"
        elif price < ctx.sma_50_1d < ctx.sma_200_1d:
            ctx.trend = "bearish"
        else:
            ctx.trend = "mixed"

    if len(h1) >= 20:
        highs, lows = ind.swing_points(h1.iloc[-240:], width=3)
        ctx.structure_1h = ind.market_structure(highs, lows)
        tolerance = (ctx.atr_1h or price * 0.001) * 0.5
        ctx.support, ctx.resistance = ind.support_resistance(highs, lows, price, tolerance)

    vol = ind.realized_vol(d1["close"], 20, 252) if len(d1) else pd.Series(dtype=float)
    ctx.realized_vol_1d_pct = _last(vol)
    if ctx.realized_vol_1d_pct is not None and len(vol.dropna()) >= 120:
        history = vol.dropna().iloc[-250:]
        rank = float((history < ctx.realized_vol_1d_pct).mean())
        ctx.volatility_regime = "high" if rank >= 0.75 else "low" if rank <= 0.25 else "normal"
    else:
        ctx.limitations.append("Not enough history to classify the volatility regime")

    for days, attr_hi, attr_lo in ((1, "high_1d", "low_1d"), (5, "high_5d", "low_5d"),
                                   (20, "high_20d", "low_20d")):
        if len(d1) >= days:
            window = d1.iloc[-days:]
            setattr(ctx, attr_hi, float(window["high"].max()))
            setattr(ctx, attr_lo, float(window["low"].min()))

    _cross_asset(conn, ctx, cutoff, h1)
    return ctx


def _cross_asset(conn, ctx: MarketContext, cutoff: datetime, gold_h1: pd.DataFrame) -> None:
    dxy = _bars(conn, DXY, cutoff, 40)
    if dxy.empty:
        ctx.limitations.append("Dollar index proxy unavailable")
    else:
        dxy_d1 = resample(dxy, "1d", cutoff)
        ctx.dxy = float(dxy["close"].iloc[-1])
        if len(dxy_d1) >= 2:
            ctx.dxy_change_1d_pct = round(_pct(ctx.dxy, float(dxy_d1["close"].iloc[-2])), 3)
        if len(dxy_d1) >= 6:
            ctx.dxy_change_5d_pct = round(_pct(ctx.dxy, float(dxy_d1["close"].iloc[-6])), 3)
        dxy_h1 = resample(dxy, "1h", cutoff)
        ctx.corr_gold_dxy_1h_20d = ind.rolling_correlation(
            np.log(gold_h1["close"]).diff(), np.log(dxy_h1["close"]).diff(), 20 * 20)
        if ctx.corr_gold_dxy_1h_20d is None:
            ctx.limitations.append("Too little overlapping data for gold/dollar correlation")

    ief = _bars(conn, IEF, cutoff, 40)
    if not ief.empty:
        ief_h1 = resample(ief, "1h", cutoff)
        ctx.corr_gold_ief_1h_20d = ind.rolling_correlation(
            np.log(gold_h1["close"]).diff(), np.log(ief_h1["close"]).diff(), 100)
    else:
        ctx.limitations.append("Intraday Treasury proxy (IEF) unavailable")

    # Yields: the value for day D is only used once day D has ended.
    for key, attr, change_attr in ((UST2Y, "ust2y", "ust2y_change_5d_bp"),
                                   (UST10Y, "ust10y", "ust10y_change_5d_bp")):
        series = _daily_values(conn, key, cutoff, 120)
        if series.empty:
            ctx.limitations.append(f"{key[1]} daily yield unavailable")
            continue
        setattr(ctx, attr, float(series.iloc[-1]))
        if len(series) >= 6:
            setattr(ctx, change_attr, round((series.iloc[-1] - series.iloc[-6]) * 100, 1))
    ten = _daily_values(conn, UST10Y, cutoff, 200)
    if not ten.empty and len(gold_h1):
        gold_d1 = gold_h1["close"].resample("1D").last().dropna()
        gold_d1.index = gold_d1.index.normalize()
        ctx.corr_gold_10y_1d_60d = ind.rolling_correlation(
            np.log(gold_d1).diff(), ten.diff(), 60)
    ctx.limitations.append("Intraday 2Y/10Y yields are not available from free sources")
