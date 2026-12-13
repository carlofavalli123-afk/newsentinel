-- Calendar provenance: how an event's time was determined, and free-text notes.
ALTER TABLE events ADD COLUMN time_source TEXT;
ALTER TABLE events ADD COLUMN notes TEXT;
ALTER TABLE event_types ADD COLUMN source_series TEXT;

CREATE INDEX idx_price_bars_time ON price_bars(timeframe, open_time_utc);
