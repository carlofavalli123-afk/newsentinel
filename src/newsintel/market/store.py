"""Storing price bars. Every bar belongs to one provider instrument; feeds are never mixed."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable

from newsintel.calendar.store import provider_id
from newsintel.providers.dukascopy import INSTRUMENTS, Candle
from newsintel.timeutil import to_utc_iso, utc_now_iso

# Daily yield series from FRED, stored as 1d bars with open=high=low=close=value.
YIELD_SERIES = {"DGS2": "UST2Y", "DGS10": "UST10Y"}


def ensure_instruments(conn: sqlite3.Connection) -> None:
    now = utc_now_iso()
    duk = provider_id(conn, "dukascopy")
    for spec in INSTRUMENTS.values():
        conn.execute(
            "INSERT OR IGNORE INTO instruments(provider_id, provider_symbol, canonical,"
            " description, price_side, volume_kind, is_proxy, created_at_utc)"
            " VALUES (?, ?, ?, ?, 'bid', 'provider_tick_volume', ?, ?)",
            (duk, spec.display_symbol, spec.canonical, f"Dukascopy {spec.display_symbol}",
             int(spec.is_proxy), now),
        )
    fred = provider_id(conn, "fred")
    for series, canonical in YIELD_SERIES.items():
        conn.execute(
            "INSERT OR IGNORE INTO instruments(provider_id, provider_symbol, canonical,"
            " description, price_side, volume_kind, is_proxy, created_at_utc)"
            " VALUES (?, ?, ?, ?, 'value', 'none', 0, ?)",
            (fred, series, canonical, f"FRED {series} daily yield (%)", now),
        )


def instrument_id(conn: sqlite3.Connection, provider: str, provider_symbol: str) -> int:
    row = conn.execute(
        "SELECT i.id FROM instruments i JOIN providers p ON p.id = i.provider_id "
        "WHERE p.code=? AND i.provider_symbol=?", (provider, provider_symbol),
    ).fetchone()
    if row is None:
        raise KeyError(f"instrument {provider}:{provider_symbol} not registered")
    return int(row[0])


def insert_candles(conn: sqlite3.Connection, instrument: int, timeframe: str,
                   candles: Iterable[Candle]) -> int:
    now = utc_now_iso()
    rows = [(instrument, timeframe, to_utc_iso(c.open_time_utc), c.open, c.high, c.low,
             c.close, c.volume, now) for c in candles]
    before = conn.total_changes
    conn.executemany(
        "INSERT OR IGNORE INTO price_bars(instrument_id, timeframe, open_time_utc, open, high,"
        " low, close, volume, retrieved_at_utc) VALUES (?,?,?,?,?,?,?,?,?)", rows)
    return conn.total_changes - before


def insert_daily_values(conn: sqlite3.Connection, instrument: int,
                        values: Iterable[tuple[str, float]]) -> int:
    now = utc_now_iso()
    rows = [(instrument, "1d", f"{day}T00:00:00Z", v, v, v, v, None, now) for day, v in values]
    before = conn.total_changes
    conn.executemany(
        "INSERT OR IGNORE INTO price_bars(instrument_id, timeframe, open_time_utc, open, high,"
        " low, close, volume, retrieved_at_utc) VALUES (?,?,?,?,?,?,?,?,?)", rows)
    return conn.total_changes - before
