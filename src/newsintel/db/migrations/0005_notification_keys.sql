-- Each notification has a stable key so the same alert is never shown twice.
ALTER TABLE notifications ADD COLUMN dedupe_key TEXT;
CREATE UNIQUE INDEX idx_notifications_dedupe ON notifications(dedupe_key);
CREATE INDEX idx_notifications_time ON notifications(created_at_utc);
