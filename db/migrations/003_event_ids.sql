BEGIN;

-- Keep processed IDs separately so pruning detail rows cannot allow an old replay.
CREATE TABLE IF NOT EXISTS processed_click_events (
    event_key TEXT PRIMARY KEY
);

CREATE INDEX IF NOT EXISTS idx_click_events_processed_at ON click_events (processed_at);

COMMIT;
