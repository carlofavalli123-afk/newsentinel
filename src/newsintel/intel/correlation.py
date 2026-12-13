"""News correlation engine: how economic events and markets relate to each other.

Three kinds of analysis, all reported with their sample sizes and labelled as statistical
association, never as cause and effect:

1. Macro relationships: does a change in one indicator go with a change in another
   released later (for example CPI before the next FOMC decision)? Spearman rank
   correlation between the change versus the previous value of each pair.
2. Event combinations: when two events are released close together, are gold's reactions
   stronger when both point the same way (aligned) than when they conflict?
3. Market correlations: daily gold returns against the dollar index and the 10-year yield.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np
import pandas as pd

from newsintel.calendar.catalogue import BY_CODE
from newsintel.intel._stats import welch_t
from newsintel.market.context import DXY, GOLD, UST10Y
from newsintel.market.store import instrument_id
from newsintel.stats.dataset import _released_series
from newsintel.timeutil import to_utc_iso

CAVEAT = "Statistical association only; it does not show that one causes the other."
MIN_PAIRS = 12
MIN_GROUP = 10
T_SIGNIFICANT = 2.0

MACRO_PAIRS: tuple[tuple[str, str, str], ...] = (
    ("US_CPI_MOM", "US_FOMC_RATE", "CPI and Federal Reserve decisions"),
    ("US_CORE_PCE_MOM", "US_FOMC_RATE", "PCE and interest rates"),
    ("US_NFP", "US_UNEMPLOYMENT", "NFP and unemployment"),
    ("US_AHE_MOM", "US_CPI_MOM", "Wage growth and inflation"),
    ("US_RETAIL_SALES_MOM", "US_GDP_QOQ", "Retail Sales and economic growth"),
    ("US_GDP_QOQ", "US_FOMC_RATE", "GDP and Federal Reserve expectations"),
)

COMBINATIONS: tuple[tuple[str, str, int, str], ...] = (
    ("US_NFP", "US_UNEMPLOYMENT", 0, "NFP with the unemployment rate (same release)"),
    ("US_NFP", "US_AHE_MOM", 0, "NFP with average hourly earnings (same release)"),
    ("US_CPI_MOM", "US_CORE_CPI_MOM", 0, "Headline with core CPI (same release)"),
    ("US_CPI_MOM", "US_PPI_MOM", 3, "CPI with PPI released within 3 days"),
    ("US_RETAIL_SALES_MOM", "US_CPI_MOM", 3, "Retail Sales with CPI within 3 days"),
)


@dataclass
class MacroRelationship:
    first: str
    second: str
    title: str
    n: int
    spearman: float | None
    finding: str
    caveat: str = CAVEAT


@dataclass
class CombinationEffect:
    first: str
    second: str
    title: str
    horizon: int
    n_aligned: int
    n_conflicting: int
    mean_abs_move_atr_aligned: float | None
    mean_abs_move_atr_conflicting: float | None
    t_stat: float | None
    finding: str
    caveat: str = CAVEAT


@dataclass
class MarketCorrelation:
    pair: str
    n_days: int
    full_period: float | None
    last_60d: float | None
    rolling_60d: list[tuple[str, float]] = field(default_factory=list)
    caveat: str = CAVEAT


def _changes(conn: sqlite3.Connection, code: str) -> pd.DataFrame:
    series = _released_series(conn, code)
    series["change"] = series["value"] - series["previous"]
    return series.dropna(subset=["change"])


def macro_relationship(conn: sqlite3.Connection, first: str, second: str,
                       title: str) -> MacroRelationship:
    """Pair each release of ``second`` with the latest ``first`` released before it."""
    a, b = _changes(conn, first), _changes(conn, second)
    if a.empty or b.empty:
        return MacroRelationship(first, second, title, 0, None, "no released data yet")
    paired = pd.merge_asof(b.sort_values("time"), a[["time", "change"]].sort_values("time"),
                           on="time", direction="backward", allow_exact_matches=False,
                           suffixes=("_second", "_first")).dropna(
        subset=["change_first", "change_second"])
    n = len(paired)
    if n < MIN_PAIRS:
        return MacroRelationship(first, second, title, n, None,
                                 f"only {n} pairs; at least {MIN_PAIRS} are needed")
    rho = paired["change_first"].corr(paired["change_second"], method="spearman")
    rho = None if pd.isna(rho) else float(rho)
    if rho is None:
        finding = "no variation to measure"
    else:
        strength = "strong" if abs(rho) >= 0.5 else ("moderate" if abs(rho) >= 0.3 else "weak")
        finding = f"{strength} {'positive' if rho > 0 else 'negative'} association " \
                  f"(rho {rho:+.2f}, n={n})"
    return MacroRelationship(first, second, title, n, rho, finding)


def _mean(values: list[float]) -> float | None:
    return float(np.mean(values)) if values else None


def _implied(code: str, change: float) -> int:
    sign = BY_CODE[code].theory_sign or 0
    return int(np.sign(change) * sign)


def combination_effect(conn: sqlite3.Connection, frame: pd.DataFrame, first: str, second: str,
                       window_days: int, title: str, horizon: int = 60) -> CombinationEffect:
    """Gold's reaction to ``first`` when ``second`` came out within ``window_days``."""
    reactions = frame[(frame["type_code"] == first) & (frame["horizon"] == horizon)
                      & frame["pre_atr_1h"].notna() & (frame["pre_atr_1h"] > 0)
                      & frame["change_vs_previous"].notna()]
    others = _changes(conn, second)
    aligned, conflicting = [], []
    window = pd.Timedelta(days=window_days)
    for r in reactions.itertuples(index=False):
        near = others[(others["time"] - r.release_utc).abs() <= window]
        if near.empty:
            continue
        x = _implied(first, r.change_vs_previous)
        y = _implied(second, float(near["change"].iloc[0]))
        if x == 0 or y == 0:
            continue
        (aligned if x == y else conflicting).append(abs(r.move_usd) / r.pre_atr_1h)
    t = welch_t(aligned, conflicting)
    if len(aligned) < MIN_GROUP or len(conflicting) < MIN_GROUP:
        finding = (f"not enough history ({len(aligned)} aligned, {len(conflicting)} "
                   f"conflicting; {MIN_GROUP} of each are needed)")
    elif t is not None and abs(t) > T_SIGNIFICANT:
        finding = (f"reactions were {'stronger' if t > 0 else 'weaker'} when both releases "
                   f"pointed the same way (t={t:.2f})")
    else:
        finding = "no significant difference between aligned and conflicting releases"
    return CombinationEffect(first, second, title, horizon, len(aligned), len(conflicting),
                             _mean(aligned), _mean(conflicting), t, finding)


def _daily_closes(conn: sqlite3.Connection, key: tuple[str, str], start: datetime,
                  cutoff: datetime) -> pd.Series:
    inst = instrument_id(conn, *key)
    rows = conn.execute(
        "SELECT substr(open_time_utc, 1, 10) AS d, close, MAX(open_time_utc) FROM price_bars"
        " WHERE instrument_id=? AND timeframe IN ('1m', '1d') AND open_time_utc>=?"
        " AND open_time_utc<? GROUP BY d ORDER BY d",
        (inst, to_utc_iso(start), to_utc_iso(cutoff))).fetchall()
    return pd.Series({r[0]: r[1] for r in rows}, dtype=float)


def market_correlations(conn: sqlite3.Connection, start: datetime, cutoff: datetime
                        ) -> list[MarketCorrelation]:
    gold = _daily_closes(conn, GOLD, start, cutoff).pct_change()
    out = []
    for name, key, transform in (("Gold vs dollar index", DXY, "pct"),
                                 ("Gold vs 10-year yield", UST10Y, "diff")):
        other = _daily_closes(conn, key, start, cutoff)
        other = other.pct_change() if transform == "pct" else other.diff()
        joined = pd.concat([gold, other], axis=1, join="inner").dropna()
        n = len(joined)
        if n < 60:
            out.append(MarketCorrelation(name, n, None, None))
            continue
        full = float(joined.iloc[:, 0].corr(joined.iloc[:, 1]))
        rolling = joined.iloc[:, 0].rolling(60).corr(joined.iloc[:, 1]).dropna()
        out.append(MarketCorrelation(name, n, full, float(rolling.iloc[-1]),
                                     [(d, float(v)) for d, v in rolling.items()]))
    return out


def analyse(conn: sqlite3.Connection, frame: pd.DataFrame, start: datetime,
            cutoff: datetime) -> dict:
    return {
        "macro": [macro_relationship(conn, a, b, t) for a, b, t in MACRO_PAIRS],
        "combinations": [combination_effect(conn, frame, a, b, w, t)
                         for a, b, w, t in COMBINATIONS],
        "markets": market_correlations(conn, start, cutoff),
        "caveat": CAVEAT,
    }
