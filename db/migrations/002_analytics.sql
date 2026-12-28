BEGIN;

-- Detail rows power /recent. Keep the legacy fields for data already stored.
CREATE TABLE IF NOT EXISTS click_events (
    id SERIAL PRIMARY KEY,
    short_code VARCHAR(16) NOT NULL,
    ip_address VARCHAR(45),
    user_agent TEXT,
    referer TEXT,
    clicked_at TIMESTAMP NOT NULL,
    processed_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_click_events_short_code ON click_events (short_code);
CREATE INDEX IF NOT EXISTS idx_click_events_clicked_at ON click_events (clicked_at);

-- One bucket per code and hour lets the worker increment aggregates atomically.
CREATE TABLE IF NOT EXISTS click_stats_hourly (
    short_code VARCHAR(16) NOT NULL,
    hour TIMESTAMP NOT NULL,
    clicks INTEGER DEFAULT 0,
    unique_ips INTEGER DEFAULT 0,
    PRIMARY KEY (short_code, hour)
);

COMMIT;
