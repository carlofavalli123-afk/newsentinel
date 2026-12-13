-- Measured XAUUSD reactions to released events. Derived from stored prices; one row per
-- event, horizon and measurement method. Insert-only, like other history.
CREATE TABLE event_reactions (
    event_id            INTEGER NOT NULL REFERENCES events(id),
    horizon_minutes     INTEGER NOT NULL CHECK (horizon_minutes IN (5, 15, 30, 60, 120, 240)),
    method_version      TEXT NOT NULL,
    instrument_id       INTEGER NOT NULL REFERENCES instruments(id),
    status              TEXT NOT NULL CHECK (status IN ('ok', 'missing_prices')),
    start_price         REAL,
    end_price           REAL,
    move_usd            REAL,
    move_pct            REAL,
    max_up_usd          REAL,
    max_down_usd        REAL,
    range_usd           REAL,
    neutral_band_usd    REAL,
    direction           TEXT CHECK (direction IN ('LONG', 'SHORT', 'NEUTRAL')),
    pre_atr_1h          REAL,
    pre_trend_5d_pct    REAL,
    pre_dxy_5d_pct      REAL,
    detail              TEXT,
    computed_at_utc     TEXT NOT NULL,
    PRIMARY KEY (event_id, horizon_minutes, method_version),
    CHECK (status = 'missing_prices' OR (direction IS NOT NULL AND move_usd IS NOT NULL))
) WITHOUT ROWID;

CREATE TRIGGER event_reactions_no_update BEFORE UPDATE ON event_reactions
BEGIN SELECT RAISE(ABORT, 'reactions are append-only'); END;
CREATE TRIGGER event_reactions_no_delete BEFORE DELETE ON event_reactions
BEGIN SELECT RAISE(ABORT, 'historical records are never deleted'); END;
