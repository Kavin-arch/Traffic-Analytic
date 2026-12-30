-- Supports the active-source lookup used by the dashboard source selector.
CREATE INDEX IF NOT EXISTS traffic_events_time_source_idx
    ON traffic_events (timestamp DESC, source);
