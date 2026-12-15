-- Add weather provenance while remaining safe for existing Phase 1 databases.
ALTER TABLE weather_data
    ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'open-meteo';

CREATE INDEX IF NOT EXISTS weather_data_source_time_idx
    ON weather_data (source, timestamp DESC);
