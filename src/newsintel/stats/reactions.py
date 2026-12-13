"""Measuring how XAUUSD reacted to each released event.

Method ``r1``:
- start price: close of the last 1-minute bar that ended at or before the release time;
- end price: close of the last bar that ended at or before release + horizon;
- the start bar must end within 15 minutes of the release, the end bar within 15 minutes of
  the horizon end, otherwise the reaction is not measured (missing prices);
- NEUTRAL when |move| is inside a band of 0.25 x ATR(1h, 14 bars before the event)
  x sqrt(horizon / 60 min). The band scales with volatility so "neutral" means the same
  thing in quiet and busy markets.
"""

from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta

import pandas as pd

from newsintel.calendar.store import provider_id
from newsintel.market import indicators as ind
from newsintel.market.bars import load_bars, resample
from newsintel.market.store import instrument_id
from newsintel.sync.engine import get_checkpoint
from newsintel.timeutil import parse_utc_iso, utc_now_iso

METHOD = "r1"
HORIZONS = (5, 15, 30, 60, 120, 240)
NEUTRAL_K = 0.25
MAX_GAP = timedelta(minutes=15)


@dataclass(frozen=True)
class Reaction:
    horizon_minutes: int
    status: str
    start_price: float | None = None
    end_price: float | None = None
    move_usd: float | None = None
    move_pct: float | None = None
    max_up_usd: float | None = None
    max_down_usd: float | None = None
    range_usd: float | None = None
    neutral_band_usd: float | None = None
    direction: str | None = None
    detail: str | None = None


def neutral_band(atr_1h: float, horizon_minutes: int) -> float:
    return NEUTRAL_K * atr_1h * math.sqrt(horizon_minutes / 60)


def classify(move: float, band: float) -> str:
    if abs(move) <= band:
        return "NEUTRAL"
    return "LONG" if move > 0 else "SHORT"


def measure(bars: pd.DataFrame, release: datetime, atr_1h: float | None) -> list[Reaction]:
    """Reactions at every horizon from 1-minute bars around ``release``."""
    out = []
    ends = bars.index + pd.Timedelta(minutes=1)
    before = bars[ends <= pd.Timestamp(release)]
    last_end = before.index[-1] + pd.Timedelta(minutes=1) if not before.empty else None
    if last_end is None or pd.Timestamp(release) - last_end > MAX_GAP:
        return [Reaction(h, "missing_prices", detail="no price just before release")
                for h in HORIZONS]
    start = float(before["close"].iloc[-1])
    for h in HORIZONS:
        stop = pd.Timestamp(release + timedelta(minutes=h))
        window = bars[(bars.index >= pd.Timestamp(release)) & (ends <= stop)]
        if window.empty or stop - (window.index[-1] + pd.Timedelta(minutes=1)) > MAX_GAP:
            out.append(Reaction(h, "missing_prices", detail="no price at horizon end"))
            continue
        if atr_1h is None or atr_1h <= 0:
            out.append(Reaction(h, "missing_prices", detail="no pre-event ATR"))
            continue
        end = float(window["close"].iloc[-1])
        move = end - start
        band = neutral_band(atr_1h, h)
        out.append(Reaction(
            h, "ok", start, end, move, move / start * 100,
            float(window["high"].max()) - start, float(window["low"].min()) - start,
            float(window["high"].max() - window["low"].min()), band, classify(move, band)))
    return out


def pre_event_features(gold: pd.DataFrame, dxy: pd.DataFrame,
                       release: datetime) -> tuple[float | None, float | None, float | None]:
    """ATR(1h), gold 5-day change and dollar 5-day change, from data before the release."""
    h1 = resample(gold, "1h", release)
    atr = ind.atr(h1).dropna()
    atr_1h = float(atr.iloc[-1]) if not atr.empty else None
    d1 = resample(gold, "1d", release)
    trend = (float(d1["close"].iloc[-1] / d1["close"].iloc[-6] - 1) * 100
             if len(d1) >= 6 else None)
    dxy_change = None
    if not dxy.empty:
        dd = resample(dxy, "1d", release)
        if len(dd) >= 6:
            dxy_change = float(dd["close"].iloc[-1] / dd["close"].iloc[-6] - 1) * 100
    return atr_1h, trend, dxy_change


def pending_reaction_count(conn: sqlite3.Connection) -> int:
    row = conn.execute(
        "SELECT COUNT(*) FROM events e WHERE e.status='released' AND e.time_known=1 AND "
        "NOT EXISTS (SELECT 1 FROM event_reactions r WHERE r.event_id=e.id AND "
        "r.method_version=?)", (METHOD,)).fetchone()
    return int(row[0])


def compute_pending_reactions(conn: sqlite3.Connection, limit: int | None = None,
                              on_event=None) -> int:
    """Measure reactions for released events not yet measured. Returns events processed."""
    gold_id = instrument_id(conn, "dukascopy", "XAU/USD")
    try:
        dxy_id = instrument_id(conn, "dukascopy", "DOLLAR.IDX/USD")
    except KeyError:
        dxy_id = None
    covered = get_checkpoint(conn, provider_id(conn, "dukascopy"), "bars:XAU/USD:1m")
    if covered is None:
        return 0
    rows = conn.execute(
        "SELECT e.id, e.scheduled_at_utc FROM events e WHERE e.status='released' AND "
        "e.time_known=1 AND e.scheduled_at_utc <= ? AND NOT EXISTS (SELECT 1 FROM "
        "event_reactions r WHERE r.event_id=e.id AND r.method_version=?) "
        "ORDER BY e.scheduled_at_utc",
        (covered, METHOD),
    ).fetchall()
    done = 0
    for event_id, scheduled in rows[:limit] if limit else rows:
        release = parse_utc_iso(scheduled)
        horizon_end = release + timedelta(minutes=max(HORIZONS))
        if horizon_end.strftime("%Y-%m-%dT%H:%M:%SZ") > covered:
            continue  # prices for the whole window are not downloaded yet
        gold = load_bars(conn, gold_id, "1m", release - timedelta(days=9), horizon_end)
        dxy = (load_bars(conn, dxy_id, "1m", release - timedelta(days=9), release)
               if dxy_id else pd.DataFrame())
        pre = gold[gold.index < pd.Timestamp(release)]
        atr_1h, trend, dxy_change = pre_event_features(pre, dxy, release)
        reactions = measure(gold, release, atr_1h)
        now = utc_now_iso()
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.executemany(
                "INSERT OR IGNORE INTO event_reactions(event_id, horizon_minutes, method_version,"
                " instrument_id, status, start_price, end_price, move_usd, move_pct, max_up_usd,"
                " max_down_usd, range_usd, neutral_band_usd, direction, pre_atr_1h,"
                " pre_trend_5d_pct, pre_dxy_5d_pct, detail, computed_at_utc)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [(event_id, r.horizon_minutes, METHOD, gold_id, r.status, r.start_price,
                  r.end_price, r.move_usd, r.move_pct, r.max_up_usd, r.max_down_usd, r.range_usd,
                  r.neutral_band_usd, r.direction, atr_1h, trend, dxy_change, r.detail, now)
                 for r in reactions],
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        done += 1
        if on_event:
            on_event()
    return done
