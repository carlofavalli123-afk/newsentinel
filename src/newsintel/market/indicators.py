"""Technical indicators. Each returns NaN until it has enough data; nothing is padded."""

from __future__ import annotations

import numpy as np
import pandas as pd


def true_range(bars: pd.DataFrame) -> pd.Series:
    prev_close = bars["close"].shift(1)
    ranges = pd.concat([
        bars["high"] - bars["low"],
        (bars["high"] - prev_close).abs(),
        (bars["low"] - prev_close).abs(),
    ], axis=1)
    tr = ranges.max(axis=1)
    tr.iloc[:1] = (bars["high"] - bars["low"]).iloc[:1]
    return tr


def _wilder(series: pd.Series, period: int) -> pd.Series:
    """Wilder smoothing seeded with a simple mean of the first ``period`` values."""
    values = series.to_numpy(dtype=float)
    out = np.full(len(values), np.nan)
    if len(values) < period:
        return pd.Series(out, index=series.index)
    out[period - 1] = np.nanmean(values[:period])
    for i in range(period, len(values)):
        out[i] = (out[i - 1] * (period - 1) + values[i]) / period
    return pd.Series(out, index=series.index)


def atr(bars: pd.DataFrame, period: int = 14) -> pd.Series:
    return _wilder(true_range(bars), period)


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gains = delta.clip(lower=0).iloc[1:]
    losses = (-delta.clip(upper=0)).iloc[1:]
    avg_gain = _wilder(gains, period)
    avg_loss = _wilder(losses, period)
    rs = avg_gain / avg_loss
    out = 100 - 100 / (1 + rs)
    out[(avg_loss == 0) & avg_gain.notna()] = 100.0
    return out.reindex(close.index)


def sma(close: pd.Series, period: int) -> pd.Series:
    return close.rolling(period, min_periods=period).mean()


def ema(close: pd.Series, period: int) -> pd.Series:
    out = close.ewm(span=period, adjust=False, min_periods=period).mean()
    return out


def realized_vol(close: pd.Series, window: int, periods_per_year: float) -> pd.Series:
    """Annualised standard deviation of log returns, in percent."""
    returns = np.log(close).diff()
    return returns.rolling(window, min_periods=window).std() * np.sqrt(periods_per_year) * 100


def swing_points(bars: pd.DataFrame, width: int = 3) -> tuple[pd.Series, pd.Series]:
    """Swing highs and lows: a bar higher (lower) than ``width`` bars on each side.

    A swing is only confirmed ``width`` bars later, so the last ``width`` bars never
    contain one. That keeps the result free of look-ahead.
    """
    highs, lows = bars["high"], bars["low"]
    window = 2 * width + 1
    is_high = highs == highs.rolling(window, center=True).max()
    is_low = lows == lows.rolling(window, center=True).min()
    return highs[is_high.fillna(False)], lows[is_low.fillna(False)]


def market_structure(swing_highs: pd.Series, swing_lows: pd.Series) -> str:
    """'uptrend' (higher highs and higher lows), 'downtrend', 'range' or 'unknown'."""
    if len(swing_highs) < 2 or len(swing_lows) < 2:
        return "unknown"
    hh = swing_highs.iloc[-1] > swing_highs.iloc[-2]
    hl = swing_lows.iloc[-1] > swing_lows.iloc[-2]
    if hh and hl:
        return "uptrend"
    if not hh and not hl:
        return "downtrend"
    return "range"


def support_resistance(swing_highs: pd.Series, swing_lows: pd.Series, price: float,
                       tolerance: float) -> tuple[list[float], list[float]]:
    """Cluster swing levels within ``tolerance`` and return the nearest levels below
    (support) and above (resistance) the current price, closest first."""
    levels = sorted(list(swing_highs.to_numpy()) + list(swing_lows.to_numpy()))
    clusters: list[list[float]] = []
    for level in levels:
        if clusters and level - clusters[-1][-1] <= tolerance:
            clusters[-1].append(level)
        else:
            clusters.append([level])
    centres = [float(np.mean(c)) for c in clusters if len(c) >= 2]
    support = sorted((c for c in centres if c < price), reverse=True)[:3]
    resistance = sorted(c for c in centres if c > price)[:3]
    return support, resistance


def rolling_correlation(a: pd.Series, b: pd.Series, window: int) -> float | None:
    joined = pd.concat([a, b], axis=1, join="inner").dropna()
    if len(joined) < window:
        return None
    tail = joined.iloc[-window:]
    value = tail.iloc[:, 0].corr(tail.iloc[:, 1])
    return None if pd.isna(value) else float(value)
