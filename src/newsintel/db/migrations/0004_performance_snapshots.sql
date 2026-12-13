-- Periodic performance reports, kept forever so the trend over time can be shown.
CREATE TABLE performance_snapshots (
    id                  INTEGER PRIMARY KEY,
    created_at_utc      TEXT NOT NULL,
    scope               TEXT NOT NULL,          -- 'live' (evaluated predictions) or 'backtest'
    model_version_id    INTEGER REFERENCES model_versions(id),
    report_json         TEXT NOT NULL
);
CREATE INDEX idx_performance_snapshots_time ON performance_snapshots(scope, created_at_utc);
CREATE TRIGGER performance_snapshots_no_update BEFORE UPDATE ON performance_snapshots
BEGIN SELECT RAISE(ABORT, 'performance snapshots are append-only'); END;
CREATE TRIGGER performance_snapshots_no_delete BEFORE DELETE ON performance_snapshots
BEGIN SELECT RAISE(ABORT, 'historical records are never deleted'); END;
