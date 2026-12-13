"""Loading bars from the database without look-ahead, and resampling.

``load_bars`` only returns bars that had fully closed at ``cutoff``: a 1-minute bar that
opened at 13:29 is complete at 13:30. Higher timeframes are built from 1-minute bars and a
partially formed final bar is dropped.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

import pandas as pd

from newsintel.timeutil import to_utc_iso

TIMEFRAMES = {"1m": "1min", "5m": "5min", "15m": "15min", "1h": "1h", "4h": "4h", "1d": "1D"}
TF_MINUTES = {"1m": 1, "5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440}


def load_bars(conn: sqlite3.Connection, instrument_id: int, timeframe: str,
              start: datetime, cutoff: datetime) -> pd.DataFrame:
    """Bars of one instrument that opened at or after ``start`` and closed by ``cutoff``."""
    last_open = cutoff - timedelta(minutes=TF_MINUTES[timeframe])
    rows = conn.execute(
        "SELECT open_time_utc, open, high, low, close, volume FROM price_bars "
        "WHERE instrument_id=? AND timeframe=? AND open_time_utc>=? AND open_time_utc<=? "
        "ORDER BY open_time_utc",
        (instrument_id, timeframe, to_utc_iso(start), to_utc_iso(last_open)),
    ).fetchall()
    frame = pd.DataFrame([tuple(r) for r in rows],
                         columns=["time", "open", "high", "low", "close", "volume"])
    frame["time"] = pd.to_datetime(frame["time"], utc=True)
    return frame.set_index("time")


def resample(bars: pd.DataFrame, timeframe: str, cutoff: datetime | None = None) -> pd.DataFrame:
    """Aggregate 1-minute bars. Bars with no trades are left out, never filled."""
    if bars.empty:
        return bars
    rule = TIMEFRAMES[timeframe]
    out = bars.resample(rule, label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    )
    out = out.dropna(subset=["open", "close"])
    if cutoff is not None:
        complete = out.index + pd.Timedelta(minutes=TF_MINUTES[timeframe]) <= pd.Timestamp(cutoff)
        out = out[complete]
    no_volume = bars["volume"].isna().all()
    if no_volume:
        out["volume"] = float("nan")
    return out
