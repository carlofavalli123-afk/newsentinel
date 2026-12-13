"""The reaction dataset: one row per measured event and horizon, with point-in-time
features known before each release (consensus, previous value, market regime)."""

from __future__ import annotations

import sqlite3

import numpy as np
import pandas as pd

from newsintel.stats.reactions import METHOD

_QUERY = """
SELECT e.id AS event_id, t.code AS type_code, t.category, t.importance, t.theory_sign,
       e.scheduled_at_utc AS release_utc, e.history_tier AS tier,
       r.horizon_minutes AS horizon, r.direction, r.move_usd, r.move_pct, r.range_usd,
       r.max_up_usd, r.max_down_usd, r.neutral_band_usd AS band, r.pre_atr_1h,
       r.pre_trend_5d_pct, r.pre_dxy_5d_pct,
       (SELECT o.value FROM event_observations o WHERE o.event_id=e.id AND o.kind='actual'
          AND o.value_status IN ('preliminary', 'final')
        ORDER BY o.vintage_date LIMIT 1) AS actual,
       (SELECT o.value FROM event_observations o WHERE o.event_id=e.id AND o.kind='previous'
        ORDER BY o.vintage_date LIMIT 1) AS previous,
       (SELECT c.value FROM consensus_snapshots c WHERE c.event_id=e.id
          AND c.captured_at_utc < e.scheduled_at_utc
        ORDER BY c.captured_at_utc DESC LIMIT 1) AS consensus
FROM event_reactions r
JOIN events e ON e.id = r.event_id
JOIN event_types t ON t.id = e.event_type_id
WHERE r.method_version = ? AND r.status = 'ok'
ORDER BY e.scheduled_at_utc, r.horizon_minutes
"""


def load_reaction_frame(conn: sqlite3.Connection) -> pd.DataFrame:
    rows = conn.execute(_QUERY, (METHOD,)).fetchall()
    cols = [d[0] for d in conn.execute(_QUERY, (METHOD,)).description] if rows else [
        "event_id", "type_code", "category", "importance", "theory_sign", "release_utc",
        "tier", "horizon", "direction", "move_usd", "move_pct", "range_usd", "max_up_usd",
        "max_down_usd", "band", "pre_atr_1h", "pre_trend_5d_pct", "pre_dxy_5d_pct", "actual",
        "previous", "consensus"]
    frame = pd.DataFrame([tuple(r) for r in rows], columns=cols)
    frame["release_utc"] = pd.to_datetime(frame["release_utc"], utc=True)
    frame["known_at"] = frame["release_utc"] + pd.to_timedelta(frame["horizon"], unit="m")
    frame["surprise"] = frame["actual"] - frame["consensus"]
    frame["change_vs_previous"] = frame["actual"] - frame["previous"]
    frame["has_consensus"] = frame["consensus"].notna()
    _add_regimes(conn, frame)
    return frame


def _add_regimes(conn: sqlite3.Connection, frame: pd.DataFrame) -> None:
    """Regime labels from information published before each release."""
    frame["trend_regime"] = np.select(
        [frame["pre_trend_5d_pct"] > 1.0, frame["pre_trend_5d_pct"] < -1.0,
         frame["pre_trend_5d_pct"].notna()], ["gold_up", "gold_down", "gold_flat"], "unknown")
    frame["dxy_regime"] = np.select(
        [frame["pre_dxy_5d_pct"] > 0.5, frame["pre_dxy_5d_pct"] < -0.5,
         frame["pre_dxy_5d_pct"].notna()], ["dollar_up", "dollar_down", "dollar_flat"],
        "unknown")
    cpi = _released_series(conn, "US_CPI_YOY")
    fomc = _released_series(conn, "US_FOMC_RATE")
    frame["inflation_regime"] = [_bucket(_asof(cpi, t), 3.0, "inflation_high", "inflation_low")
                                 for t in frame["release_utc"]]
    frame["rate_regime"] = [_bucket(_asof(fomc, t), 3.0, "rates_high", "rates_low")
                            for t in frame["release_utc"]]
    frame["fed_regime"] = [_fed_stance(fomc, t) for t in frame["release_utc"]]


def _released_series(conn: sqlite3.Connection, code: str) -> pd.DataFrame:
    rows = conn.execute(
        "SELECT e.scheduled_at_utc, o.value, (SELECT p.value FROM event_observations p WHERE"
        " p.event_id=e.id AND p.kind='previous' ORDER BY p.vintage_date LIMIT 1)"
        " FROM events e JOIN event_types t ON t.id=e.event_type_id JOIN event_observations o"
        " ON o.event_id=e.id AND o.kind='actual' AND o.value_status IN ('preliminary','final')"
        " WHERE t.code=? AND e.scheduled_at_utc IS NOT NULL ORDER BY e.scheduled_at_utc",
        (code,)).fetchall()
    frame = pd.DataFrame([tuple(r) for r in rows], columns=["time", "value", "previous"])
    frame["time"] = pd.to_datetime(frame["time"], utc=True)
    return frame


def _asof(series: pd.DataFrame, t: pd.Timestamp) -> float | None:
    before = series[series["time"] < t]
    return None if before.empty else float(before["value"].iloc[-1])


def _bucket(value: float | None, threshold: float, high: str, low: str) -> str:
    if value is None:
        return "unknown"
    return high if value >= threshold else low


def _fed_stance(fomc: pd.DataFrame, t: pd.Timestamp) -> str:
    """Direction of the most recent rate change before ``t`` (holds are skipped)."""
    before = fomc[(fomc["time"] < t) & fomc["previous"].notna()]
    changes = before[before["value"] != before["previous"]]
    if changes.empty:
        return "unknown"
    last = changes.iloc[-1]
    return "easing" if last["value"] < last["previous"] else "tightening"


REGIME_COLUMNS = ("trend_regime", "dxy_regime", "inflation_regime", "rate_regime", "fed_regime")
