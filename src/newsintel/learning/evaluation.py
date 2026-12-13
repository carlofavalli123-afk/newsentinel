"""Evaluating predictions once their horizon has closed.

The outcome of a prediction is the measured reaction of its event (method r1) at the same
horizon. Each evaluation is a new, immutable row; the prediction itself is never touched.
"""

from __future__ import annotations

import sqlite3

from newsintel.stats.reactions import METHOD as REACTION_METHOD
from newsintel.timeutil import utc_now_iso

METHOD = "e1"

_PENDING = """
SELECT ph.prediction_id, ph.horizon_minutes, ph.status, ph.direction,
       r.direction AS actual, r.start_price, r.end_price, r.move_usd, r.move_pct,
       r.max_up_usd, r.max_down_usd, r.instrument_id
FROM prediction_horizons ph
JOIN predictions p ON p.id = ph.prediction_id
JOIN event_reactions r ON r.event_id = p.event_id AND r.horizon_minutes = ph.horizon_minutes
     AND r.method_version = ? AND r.status = 'ok'
WHERE NOT EXISTS (SELECT 1 FROM evaluations ev WHERE ev.prediction_id = ph.prediction_id
                  AND ev.horizon_minutes = ph.horizon_minutes AND ev.method_version = ?)
ORDER BY ph.prediction_id, ph.horizon_minutes
"""


def pending_evaluations(conn: sqlite3.Connection) -> int:
    return len(conn.execute(_PENDING, (REACTION_METHOD, METHOD)).fetchall())


def evaluate_pending(conn: sqlite3.Connection) -> list[int]:
    """Evaluate every prediction horizon whose outcome is known. Returns prediction ids."""
    rows = conn.execute(_PENDING, (REACTION_METHOD, METHOD)).fetchall()
    if not rows:
        return []
    now = utc_now_iso()
    conn.execute("BEGIN IMMEDIATE")
    try:
        for r in rows:
            if r["status"] == "ok":
                hit = int(r["direction"] == r["actual"])
                favourable, adverse = ((r["max_up_usd"], r["max_down_usd"])
                                       if r["direction"] != "SHORT"
                                       else (-r["max_down_usd"], -r["max_up_usd"]))
            else:
                hit, favourable, adverse = None, None, None
            conn.execute(
                "INSERT INTO evaluations(prediction_id, horizon_minutes, evaluated_at_utc,"
                " method_version, actual_direction, start_price, end_price, move_usd, move_pct,"
                " max_adverse_usd, max_favourable_usd, price_instrument_id, hit)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (r["prediction_id"], r["horizon_minutes"], now, METHOD, r["actual"],
                 r["start_price"], r["end_price"], r["move_usd"], r["move_pct"], adverse,
                 favourable, r["instrument_id"], hit))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return sorted({r["prediction_id"] for r in rows})
