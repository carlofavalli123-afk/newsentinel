-- NEWSINTEL schema v1.
-- Conventions:
--   * Every timestamp is an ISO-8601 UTC string ending in 'Z' (column suffix _utc).
--   * A missing value is NULL with a reason, never 0.
--   * Historical records are never deleted. Predictions and evaluations are insert-only.

-- ---------------------------------------------------------------- providers and instruments
CREATE TABLE providers (
    id              INTEGER PRIMARY KEY,
    code            TEXT NOT NULL UNIQUE,          -- e.g. 'fred', 'alfred', 'bls', 'dukascopy'
    name            TEXT NOT NULL,
    homepage        TEXT,
    licence_note    TEXT,                          -- usage terms as documented in docs/DATA_SOURCES.md
    created_at_utc  TEXT NOT NULL
);

CREATE TABLE instruments (
    id              INTEGER PRIMARY KEY,
    provider_id     INTEGER NOT NULL REFERENCES providers(id),
    provider_symbol TEXT NOT NULL,                 -- the provider's own identifier, e.g. 'XAU/USD'
    canonical       TEXT NOT NULL,                 -- e.g. 'XAUUSD', 'DXY_PROXY', 'UST10Y'
    description     TEXT,
    price_side      TEXT CHECK (price_side IN ('bid', 'ask', 'mid', 'last', 'value')),
    volume_kind     TEXT NOT NULL DEFAULT 'none'
                    CHECK (volume_kind IN ('none', 'provider_tick_volume', 'exchange_volume')),
    is_proxy        INTEGER NOT NULL DEFAULT 0 CHECK (is_proxy IN (0, 1)),
    created_at_utc  TEXT NOT NULL,
    UNIQUE (provider_id, provider_symbol, price_side)
);

-- One row per bar, per provider instrument. Feeds are never mixed: the instrument row
-- identifies the provider.
CREATE TABLE price_bars (
    instrument_id   INTEGER NOT NULL REFERENCES instruments(id),
    timeframe       TEXT NOT NULL CHECK (timeframe IN ('1m', '5m', '15m', '1h', '4h', '1d')),
    open_time_utc   TEXT NOT NULL,
    open            REAL NOT NULL,
    high            REAL NOT NULL,
    low             REAL NOT NULL,
    close           REAL NOT NULL,
    volume          REAL,                           -- NULL when the provider has no volume
    retrieved_at_utc TEXT NOT NULL,
    PRIMARY KEY (instrument_id, timeframe, open_time_utc),
    CHECK (high >= low AND high >= open AND high >= close AND low <= open AND low <= close)
) WITHOUT ROWID;

-- ---------------------------------------------------------------- economic calendar
CREATE TABLE event_types (
    id              INTEGER PRIMARY KEY,
    code            TEXT NOT NULL UNIQUE,          -- e.g. 'US_CPI_YOY', 'US_NFP'
    name            TEXT NOT NULL,
    category        TEXT NOT NULL CHECK (category IN (
                        'inflation', 'employment', 'fed', 'growth', 'treasury', 'other')),
    currency        TEXT NOT NULL DEFAULT 'USD',
    importance      TEXT NOT NULL CHECK (importance IN ('low', 'medium', 'high')),
    unit            TEXT,
    -- Expected sign of the gold reaction to a higher-than-expected print, when theory
    -- gives one: -1 (higher print is gold-bearish), +1, or NULL when ambiguous.
    theory_sign     INTEGER CHECK (theory_sign IN (-1, 1)),
    created_at_utc  TEXT NOT NULL
);

CREATE TABLE events (
    id                  INTEGER PRIMARY KEY,
    event_type_id       INTEGER NOT NULL REFERENCES event_types(id),
    reference_period    TEXT,                       -- e.g. '2025-01' for January CPI
    scheduled_at_utc    TEXT,                       -- NULL when only the date is known
    scheduled_date      TEXT NOT NULL,              -- 'YYYY-MM-DD' (US Eastern release date)
    time_known          INTEGER NOT NULL CHECK (time_known IN (0, 1)),
    status              TEXT NOT NULL DEFAULT 'scheduled'
                        CHECK (status IN ('scheduled', 'released', 'cancelled', 'postponed')),
    history_tier        TEXT NOT NULL CHECK (history_tier IN ('core', 'extended')),
    schedule_source_id  INTEGER REFERENCES providers(id),
    created_at_utc      TEXT NOT NULL,
    updated_at_utc      TEXT NOT NULL,
    UNIQUE (event_type_id, scheduled_date, reference_period)
);

-- Every value ever seen for an event: previous, actual, revisions. A revision is a new row
-- with a later vintage; nothing is overwritten.
CREATE TABLE event_observations (
    id                  INTEGER PRIMARY KEY,
    event_id            INTEGER NOT NULL REFERENCES events(id),
    kind                TEXT NOT NULL CHECK (kind IN ('actual', 'previous')),
    value               REAL,
    value_status        TEXT NOT NULL CHECK (value_status IN (
                            'preliminary', 'revised', 'final', 'missing')),
    missing_reason      TEXT,
    vintage_date        TEXT,                       -- ALFRED realtime_start or release date
    provider_id         INTEGER NOT NULL REFERENCES providers(id),
    source_ref          TEXT,                       -- series id or URL
    retrieved_at_utc    TEXT NOT NULL,
    CHECK ((value IS NULL) = (value_status = 'missing')),
    CHECK (value_status <> 'missing' OR missing_reason IS NOT NULL),
    UNIQUE (event_id, kind, provider_id, vintage_date, value_status)
);

-- Market consensus as captured before release. A capture after the scheduled time is
-- rejected so no consensus can be recorded with hindsight.
CREATE TABLE consensus_snapshots (
    id                  INTEGER PRIMARY KEY,
    event_id            INTEGER NOT NULL REFERENCES events(id),
    value               REAL NOT NULL,
    value_text          TEXT,                        -- as displayed by the provider
    captured_at_utc     TEXT NOT NULL,
    provider_id         INTEGER NOT NULL REFERENCES providers(id),
    source_ref          TEXT,
    UNIQUE (event_id, provider_id, captured_at_utc)
);

-- The app's own statistical expectation, never presented as market consensus.
CREATE TABLE model_expectations (
    id                  INTEGER PRIMARY KEY,
    event_id            INTEGER NOT NULL REFERENCES events(id),
    value               REAL NOT NULL,
    method              TEXT NOT NULL,
    data_cutoff_utc     TEXT NOT NULL,
    created_at_utc      TEXT NOT NULL
);

-- ---------------------------------------------------------------- synchronisation
CREATE TABLE sync_checkpoints (
    provider_id         INTEGER NOT NULL REFERENCES providers(id),
    dataset             TEXT NOT NULL,               -- e.g. 'series:CPIAUCSL', 'bars:XAU/USD:1m'
    covered_until_utc   TEXT,
    last_success_utc    TEXT,
    last_error          TEXT,
    PRIMARY KEY (provider_id, dataset)
);

CREATE TABLE sync_runs (
    id                  INTEGER PRIMARY KEY,
    started_at_utc      TEXT NOT NULL,
    finished_at_utc     TEXT,
    status              TEXT NOT NULL CHECK (status IN ('running', 'completed', 'partial', 'failed', 'interrupted')),
    units_total         INTEGER NOT NULL DEFAULT 0,
    units_done          INTEGER NOT NULL DEFAULT 0,
    units_failed        INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE sync_unit_results (
    id                  INTEGER PRIMARY KEY,
    sync_run_id         INTEGER NOT NULL REFERENCES sync_runs(id),
    unit                TEXT NOT NULL,
    status              TEXT NOT NULL CHECK (status IN ('ok', 'failed', 'skipped')),
    detail              TEXT,
    finished_at_utc     TEXT NOT NULL
);

-- ---------------------------------------------------------------- models
CREATE TABLE dataset_versions (
    id                  INTEGER PRIMARY KEY,
    label               TEXT NOT NULL UNIQUE,
    data_cutoff_utc     TEXT NOT NULL,
    row_count           INTEGER NOT NULL,
    content_hash        TEXT NOT NULL,
    created_at_utc      TEXT NOT NULL
);

CREATE TABLE model_versions (
    id                  INTEGER PRIMARY KEY,
    label               TEXT NOT NULL UNIQUE,         -- e.g. 'stat-v1', 'ml-2026.12.13-1'
    kind                TEXT NOT NULL CHECK (kind IN ('statistical', 'ml', 'hybrid')),
    dataset_version_id  INTEGER REFERENCES dataset_versions(id),
    params_json         TEXT NOT NULL,
    artifact_path       TEXT,
    status              TEXT NOT NULL CHECK (status IN ('candidate', 'active', 'retired', 'rejected')),
    created_at_utc      TEXT NOT NULL
);

CREATE TABLE training_runs (
    id                  INTEGER PRIMARY KEY,
    model_version_id    INTEGER NOT NULL REFERENCES model_versions(id),
    started_at_utc      TEXT NOT NULL,
    finished_at_utc     TEXT,
    outcome             TEXT CHECK (outcome IN ('promoted', 'rejected', 'failed')),
    report_json         TEXT,
    log_text            TEXT
);

-- ---------------------------------------------------------------- predictions (immutable)
CREATE TABLE predictions (
    id                  INTEGER PRIMARY KEY,
    event_id            INTEGER NOT NULL REFERENCES events(id),
    model_version_id    INTEGER NOT NULL REFERENCES model_versions(id),
    generated_at_utc    TEXT NOT NULL,
    data_cutoff_utc     TEXT NOT NULL,               -- latest information used
    context_json        TEXT NOT NULL,               -- market context and data available then
    explanation_json    TEXT NOT NULL,               -- reasons and invalidation factors
    data_quality        TEXT NOT NULL CHECK (data_quality IN ('complete', 'partial', 'poor')),
    content_hash        TEXT NOT NULL,               -- SHA-256 of the canonical record
    CHECK (data_cutoff_utc <= generated_at_utc)
);

CREATE TABLE prediction_horizons (
    prediction_id       INTEGER NOT NULL REFERENCES predictions(id),
    horizon_minutes     INTEGER NOT NULL CHECK (horizon_minutes IN (5, 15, 30, 60, 120, 240)),
    status              TEXT NOT NULL CHECK (status IN ('ok', 'insufficient_data')),
    direction           TEXT CHECK (direction IN ('LONG', 'SHORT', 'NEUTRAL')),
    p_long              REAL,
    p_short             REAL,
    p_neutral           REAL,
    confidence          REAL CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 100)),
    expected_move_usd   REAL,
    expected_move_pct   REAL,
    expected_range_usd  REAL,
    p_large_spike       REAL,
    p_reversal          REAL,
    p_continuation      REAL,
    sample_size         INTEGER NOT NULL CHECK (sample_size >= 0),
    insufficient_reason TEXT,
    PRIMARY KEY (prediction_id, horizon_minutes),
    CHECK (
        (status = 'ok'
            AND direction IS NOT NULL
            AND p_long BETWEEN 0 AND 1 AND p_short BETWEEN 0 AND 1 AND p_neutral BETWEEN 0 AND 1
            AND abs(p_long + p_short + p_neutral - 1.0) < 1e-9
            AND confidence IS NOT NULL)
        OR
        (status = 'insufficient_data'
            AND direction IS NULL AND p_long IS NULL AND p_short IS NULL AND p_neutral IS NULL
            AND confidence IS NULL AND insufficient_reason IS NOT NULL)
    )
) WITHOUT ROWID;

CREATE TABLE evaluations (
    id                  INTEGER PRIMARY KEY,
    prediction_id       INTEGER NOT NULL REFERENCES predictions(id),
    horizon_minutes     INTEGER NOT NULL,
    evaluated_at_utc    TEXT NOT NULL,
    method_version      TEXT NOT NULL,
    actual_direction    TEXT NOT NULL CHECK (actual_direction IN ('LONG', 'SHORT', 'NEUTRAL')),
    start_price         REAL NOT NULL,
    end_price           REAL NOT NULL,
    move_usd            REAL NOT NULL,
    move_pct            REAL NOT NULL,
    max_adverse_usd     REAL,
    max_favourable_usd  REAL,
    price_instrument_id INTEGER NOT NULL REFERENCES instruments(id),
    hit                 INTEGER CHECK (hit IN (0, 1)),  -- NULL when the prediction was insufficient_data
    FOREIGN KEY (prediction_id, horizon_minutes)
        REFERENCES prediction_horizons(prediction_id, horizon_minutes),
    UNIQUE (prediction_id, horizon_minutes, method_version)
);

-- ---------------------------------------------------------------- notifications
CREATE TABLE notifications (
    id                  INTEGER PRIMARY KEY,
    kind                TEXT NOT NULL,
    title               TEXT NOT NULL,
    body                TEXT NOT NULL,
    event_id            INTEGER REFERENCES events(id),
    created_at_utc      TEXT NOT NULL,
    read_at_utc         TEXT
);

-- ---------------------------------------------------------------- immutability guards
CREATE TRIGGER predictions_no_update BEFORE UPDATE ON predictions
BEGIN SELECT RAISE(ABORT, 'predictions are immutable'); END;
CREATE TRIGGER predictions_no_delete BEFORE DELETE ON predictions
BEGIN SELECT RAISE(ABORT, 'predictions are immutable'); END;

CREATE TRIGGER prediction_horizons_no_update BEFORE UPDATE ON prediction_horizons
BEGIN SELECT RAISE(ABORT, 'predictions are immutable'); END;
CREATE TRIGGER prediction_horizons_no_delete BEFORE DELETE ON prediction_horizons
BEGIN SELECT RAISE(ABORT, 'predictions are immutable'); END;
-- Horizons may only be added while the prediction is being written, never afterwards:
-- the prediction's hash covers its horizons, so a late horizon would break verification.

CREATE TRIGGER evaluations_no_update BEFORE UPDATE ON evaluations
BEGIN SELECT RAISE(ABORT, 'evaluations are immutable'); END;
CREATE TRIGGER evaluations_no_delete BEFORE DELETE ON evaluations
BEGIN SELECT RAISE(ABORT, 'evaluations are immutable'); END;
CREATE TRIGGER evaluations_after_horizon BEFORE INSERT ON evaluations
WHEN NEW.evaluated_at_utc < (
    SELECT strftime('%Y-%m-%dT%H:%M:%SZ', e.scheduled_at_utc, '+' || NEW.horizon_minutes || ' minutes')
    FROM predictions p JOIN events e ON e.id = p.event_id WHERE p.id = NEW.prediction_id)
BEGIN SELECT RAISE(ABORT, 'evaluation before the horizon has closed'); END;

CREATE TRIGGER event_observations_no_update BEFORE UPDATE ON event_observations
BEGIN SELECT RAISE(ABORT, 'observations are append-only; insert a new vintage'); END;
CREATE TRIGGER event_observations_no_delete BEFORE DELETE ON event_observations
BEGIN SELECT RAISE(ABORT, 'historical records are never deleted'); END;

CREATE TRIGGER consensus_no_update BEFORE UPDATE ON consensus_snapshots
BEGIN SELECT RAISE(ABORT, 'consensus snapshots are append-only'); END;
CREATE TRIGGER consensus_no_delete BEFORE DELETE ON consensus_snapshots
BEGIN SELECT RAISE(ABORT, 'historical records are never deleted'); END;
CREATE TRIGGER consensus_before_release BEFORE INSERT ON consensus_snapshots
WHEN NEW.captured_at_utc >= (SELECT scheduled_at_utc FROM events WHERE id = NEW.event_id)
BEGIN SELECT RAISE(ABORT, 'consensus captured at or after release time is not point-in-time'); END;

CREATE TRIGGER events_no_delete BEFORE DELETE ON events
BEGIN SELECT RAISE(ABORT, 'historical records are never deleted'); END;
CREATE TRIGGER price_bars_no_delete BEFORE DELETE ON price_bars
BEGIN SELECT RAISE(ABORT, 'historical records are never deleted'); END;
CREATE TRIGGER training_runs_no_delete BEFORE DELETE ON training_runs
BEGIN SELECT RAISE(ABORT, 'historical records are never deleted'); END;
CREATE TRIGGER model_versions_no_delete BEFORE DELETE ON model_versions
BEGIN SELECT RAISE(ABORT, 'historical records are never deleted'); END;

-- Predictions must be generated before the event and must not use data from after it.
CREATE TRIGGER predictions_pre_event BEFORE INSERT ON predictions
WHEN (SELECT scheduled_at_utc FROM events WHERE id = NEW.event_id) IS NULL
  OR NEW.generated_at_utc >= (SELECT scheduled_at_utc FROM events WHERE id = NEW.event_id)
BEGIN SELECT RAISE(ABORT, 'predictions must be generated before a scheduled release time'); END;

CREATE INDEX idx_events_scheduled ON events(scheduled_at_utc);
CREATE INDEX idx_observations_event ON event_observations(event_id, kind);
CREATE INDEX idx_predictions_event ON predictions(event_id);
CREATE INDEX idx_evaluations_prediction ON evaluations(prediction_id);
