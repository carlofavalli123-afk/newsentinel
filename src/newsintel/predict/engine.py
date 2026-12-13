"""Pre-release prediction engine.

For every scheduled event in the next days with a known release time, NEWSINTEL:
1. fits the active model on reactions fully observed before now;
2. builds the market context as of now;
3. forecasts each horizon (5 minutes to 4 hours) or marks it INSUFFICIENT DATA;
4. stores the prediction immutably, together with the context and the reasons.

A new prediction for the same event is only stored when it changes materially (any
probability moves by 10 points or more, or a horizon switches between a forecast and
INSUFFICIENT DATA). Earlier predictions are kept.

Released values are never read here: an event's actual value does not exist yet when its
prediction is made, and the database refuses predictions at or after the release time.
"""

from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import pandas as pd

from newsintel.calendar.catalogue import BY_CODE
from newsintel.db.predictions import HorizonForecast, PredictionRecord, insert_prediction
from newsintel.learning import registry
from newsintel.market.context import MarketContext, build_context
from newsintel.ml.hybrid import HybridModel, build_model
from newsintel.predict.confidence import ConfidenceInputs, confidence_score
from newsintel.stats.dataset import _bucket, _fed_stance, _released_series, load_reaction_frame
from newsintel.stats.metrics import CLASSES
from newsintel.stats.model import HORIZONS, StatisticalModel, horizon_stats, known_before
from newsintel.timeutil import parse_utc_iso, to_utc_iso

LOOKAHEAD = timedelta(days=7)
MATERIAL_CHANGE = 0.10


@dataclass
class HorizonPerformance:
    calibration_error: float | None = None
    brier_skill: float | None = None


@dataclass
class EngineResult:
    created: list[int] = field(default_factory=list)
    unchanged: int = 0
    material_changes: list[int] = field(default_factory=list)


def upcoming_events(conn: sqlite3.Connection, now: datetime) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT e.id, e.scheduled_at_utc, t.code, t.name, t.category, t.importance,"
        " t.theory_sign FROM events e JOIN event_types t ON t.id=e.event_type_id"
        " WHERE e.status='scheduled' AND e.time_known=1 AND e.scheduled_at_utc>? AND"
        " e.scheduled_at_utc<=? ORDER BY e.scheduled_at_utc",
        (to_utc_iso(now + timedelta(minutes=1)), to_utc_iso(now + LOOKAHEAD)),
    ).fetchall()


def _latest_consensus(conn, event_id: int, now_iso: str) -> float | None:
    r = conn.execute("SELECT value FROM consensus_snapshots WHERE event_id=? AND "
                     "captured_at_utc<=? ORDER BY captured_at_utc DESC LIMIT 1",
                     (event_id, now_iso)).fetchone()
    return None if r is None else float(r[0])


def _latest_previous(conn, type_code: str, now_iso: str) -> float | None:
    """The most recent released value of this event type, as first published."""
    r = conn.execute(
        "SELECT o.value FROM events e JOIN event_types t ON t.id=e.event_type_id JOIN "
        "event_observations o ON o.event_id=e.id AND o.kind='actual' AND "
        "o.value_status IN ('preliminary','final') WHERE t.code=? AND e.scheduled_at_utc<=? "
        "ORDER BY e.scheduled_at_utc DESC LIMIT 1", (type_code, now_iso)).fetchone()
    return None if r is None or r[0] is None else float(r[0])


def feature_row(conn, ev, ctx: MarketContext, now: datetime) -> pd.Series:
    now_iso = to_utc_iso(now)
    ts = pd.Timestamp(now)
    cpi = _released_series(conn, "US_CPI_YOY")
    fomc = _released_series(conn, "US_FOMC_RATE")
    cpi_now = cpi[cpi["time"] < ts]["value"]
    rate_now = fomc[fomc["time"] < ts]["value"]
    trend = ctx.change_5d_pct
    dxy = ctx.dxy_change_5d_pct
    return pd.Series({
        "event_id": ev["id"], "type_code": ev["code"], "category": ev["category"],
        "importance": ev["importance"], "theory_sign": ev["theory_sign"],
        "release_utc": pd.Timestamp(ev["scheduled_at_utc"]),
        "pre_atr_1h": ctx.atr_1h, "pre_trend_5d_pct": trend, "pre_dxy_5d_pct": dxy,
        "consensus": _latest_consensus(conn, ev["id"], now_iso),
        "previous": _latest_previous(conn, ev["code"], now_iso),
        "trend_regime": "unknown" if trend is None else
        ("gold_up" if trend > 1 else "gold_down" if trend < -1 else "gold_flat"),
        "dxy_regime": "unknown" if dxy is None else
        ("dollar_up" if dxy > 0.5 else "dollar_down" if dxy < -0.5 else "dollar_flat"),
        "inflation_regime": _bucket(None if cpi_now.empty else float(cpi_now.iloc[-1]), 3.0,
                                    "inflation_high", "inflation_low"),
        "rate_regime": _bucket(None if rate_now.empty else float(rate_now.iloc[-1]), 3.0,
                               "rates_high", "rates_low"),
        "fed_regime": _fed_stance(fomc, ts),
    })


def explain(type_name: str, type_code: str, horizon_rows: list[HorizonForecast],
            frame: pd.DataFrame, row: pd.Series, ctx: MarketContext) -> dict:
    reasons, risks = [], []
    stats_60 = horizon_stats(frame, type_code, 60)
    if stats_60.n:
        up = stats_60.counts["LONG"]
        down = stats_60.counts["SHORT"]
        reasons.append(f"In {stats_60.n} past {type_name} releases, XAUUSD was higher 1 hour "
                       f"later {up} times and lower {down} times.")
    if stats_60.n and stats_60.n < 30:
        risks.append(f"Only {stats_60.n} comparable releases: the pattern may not be reliable.")
    if row["consensus"] is not None and row["previous"] is not None:
        diff = row["consensus"] - row["previous"]
        word = "higher than" if diff > 0 else "lower than" if diff < 0 else "equal to"
        reasons.append(f"The consensus ({row['consensus']:g}) is {word} the previous value "
                       f"({row['previous']:g}).")
    else:
        risks.append("No consensus was captured for this release, so the expected surprise "
                     "cannot be judged.")
    sign = BY_CODE[type_code].theory_sign if type_code in BY_CODE else None
    if sign is not None:
        word = "bearish" if sign < 0 else "bullish"
        risks.append(f"A print above consensus is usually {word} for gold; a surprise in the "
                     "opposite direction would invalidate the forecast.")
    if ctx.trend != "unknown":
        reasons.append(f"Gold's daily trend is {ctx.trend} (price against the 50 and 200 day "
                       "averages).")
    if ctx.dxy_change_5d_pct is not None:
        reasons.append(f"The dollar index proxy moved {ctx.dxy_change_5d_pct:+.2f}% over 5 days.")
        risks.append("A dollar move against the expected reaction can reverse it.")
    if ctx.volatility_regime == "high":
        risks.append("Volatility is high: moves may be larger and less predictable.")
    # Expected reaction duration: first horizon where the typical move reaches 80% of the
    # 4-hour typical move.
    medians = {h: horizon_stats(frame, type_code, h).median_abs_move_usd for h in HORIZONS}
    duration = None
    if medians.get(240):
        for h in HORIZONS:
            if medians[h] is not None and medians[h] >= 0.8 * medians[240]:
                duration = h
                break
    return {"reasons": reasons, "invalidation": risks,
            "expected_reaction_minutes": duration,
            "context_limitations": ctx.limitations}


def contrarian_summary(frame: pd.DataFrame, type_code: str,
                       horizon_rows: list[HorizonForecast], ctx: MarketContext) -> dict:
    from dataclasses import asdict

    from newsintel.intel.contrarian import detect

    h60 = next((h for h in horizon_rows if h.horizon_minutes == 60 and h.status == "ok"), None)
    probs = ({"LONG": h60.p_long, "SHORT": h60.p_short, "NEUTRAL": h60.p_neutral}
             if h60 else None)
    sign = BY_CODE[type_code].theory_sign if type_code in BY_CODE else None
    result = detect(frame, type_code, sign, ctx, probs)
    return {"pattern": result.pattern, "conclusion": result.conclusion,
            "expected_direction": result.expected_direction,
            "evidence": [{k: (None if isinstance(v, float) and not math.isfinite(v) else v)
                          for k, v in asdict(e).items()} for e in result.evidence]}


def _material_change(conn, event_id: int, new: list[HorizonForecast]) -> tuple[bool, bool]:
    """(is_first, changed_materially) compared with the latest stored prediction."""
    last = conn.execute("SELECT id FROM predictions WHERE event_id=? ORDER BY generated_at_utc "
                        "DESC, id DESC LIMIT 1", (event_id,)).fetchone()
    if last is None:
        return True, False
    old = {r["horizon_minutes"]: r for r in conn.execute(
        "SELECT * FROM prediction_horizons WHERE prediction_id=?", (last[0],))}
    for h in new:
        o = old.get(h.horizon_minutes)
        if o is None or o["status"] != h.status:
            return False, True
        if h.status == "ok":
            for col, val in (("p_long", h.p_long), ("p_short", h.p_short),
                             ("p_neutral", h.p_neutral)):
                if abs(o[col] - val) >= MATERIAL_CHANGE:
                    return False, True
    return False, False


def generate_predictions(conn: sqlite3.Connection, now: datetime,
                         performance: dict[int, HorizonPerformance] | None = None
                         ) -> EngineResult:
    result = EngineResult()
    events = upcoming_events(conn, now)
    if not events:
        return result
    version = registry.ensure_baseline(conn)
    frame = known_before(load_reaction_frame(conn), pd.Timestamp(now))
    model = build_model(version.kind, version.params).fit(frame)
    stat = model if isinstance(model, StatisticalModel) else model.stat
    ctx = build_context(conn, now)
    performance = performance or {}
    now_iso = to_utc_iso(now)
    for ev in events:
        row = feature_row(conn, ev, ctx, now)
        horizons: list[HorizonForecast] = []
        for h in HORIZONS:
            if isinstance(model, HybridModel):
                fc = model.forecast(ev["code"], h, ctx.atr_1h, row)
                agree = model.last_agreement
            else:
                fc = model.forecast(ev["code"], h, ctx.atr_1h)
                agree = None
            if fc.probabilities is None:
                horizons.append(HorizonForecast.insufficient(h, fc.sample_size,
                                                             fc.insufficient_reason))
                continue
            perf = performance.get(h, HorizonPerformance())
            conf = confidence_score(ConfidenceInputs(
                fc.sample_size, perf.calibration_error, perf.brier_skill, agree,
                len(ctx.limitations), row["consensus"] is not None))
            probs = fc.probabilities
            horizons.append(HorizonForecast(
                h, fc.sample_size, direction=max(CLASSES, key=lambda c: probs[c]),
                p_long=probs["LONG"], p_short=probs["SHORT"], p_neutral=probs["NEUTRAL"],
                confidence=conf, expected_move_usd=fc.expected_move_usd,
                expected_move_pct=(fc.expected_abs_move_usd / ctx.price * 100
                                   if fc.expected_abs_move_usd and ctx.price else None),
                expected_range_usd=fc.expected_range_usd, p_large_spike=fc.p_large_spike,
                p_reversal=fc.p_reversal, p_continuation=fc.p_continuation))
        first, changed = _material_change(conn, ev["id"], horizons)
        if not (first or changed):
            result.unchanged += 1
            continue
        limitations = len(ctx.limitations)
        quality = ("complete" if limitations <= 1 and row["consensus"] is not None
                   else "partial" if ctx.price is not None else "poor")
        context = ctx.to_dict()
        context["features"] = {k: (None if pd.isna(v) else (v if not isinstance(v, pd.Timestamp)
                                                             else v.isoformat()))
                               for k, v in row.items()}
        explanation = explain(ev["name"], ev["code"], horizons, stat.frame, row, ctx)
        explanation["contrarian"] = contrarian_summary(stat.frame, ev["code"], horizons, ctx)
        if explanation["contrarian"]["pattern"]:
            explanation["invalidation"].append(explanation["contrarian"]["conclusion"])
        record = PredictionRecord(
            event_id=ev["id"], model_version_id=version.id, generated_at_utc=now_iso,
            data_cutoff_utc=now_iso, context=context, explanation=explanation,
            data_quality=quality, horizons=tuple(horizons))
        pid = insert_prediction(conn, record)
        result.created.append(pid)
        if changed:
            result.material_changes.append(pid)
    return result


def latest_prediction_for(conn: sqlite3.Connection, event_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM predictions WHERE event_id=? ORDER BY generated_at_utc "
                        "DESC, id DESC LIMIT 1", (event_id,)).fetchone()


def is_pre_release(prediction_generated: str, event_scheduled: str) -> bool:
    return parse_utc_iso(prediction_generated) < parse_utc_iso(event_scheduled)
