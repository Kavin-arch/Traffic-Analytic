-- Phase 1 schema. Safe to apply more than once.
CREATE EXTENSION IF NOT EXISTS timescaledb;

CREATE TABLE IF NOT EXISTS road_segments (
    road_id TEXT PRIMARY KEY,
    road_name TEXT NOT NULL,
    road_type TEXT NOT NULL,
    start_latitude DOUBLE PRECISION NOT NULL CHECK (start_latitude BETWEEN -90 AND 90),
    start_longitude DOUBLE PRECISION NOT NULL CHECK (start_longitude BETWEEN -180 AND 180),
    end_latitude DOUBLE PRECISION NOT NULL CHECK (end_latitude BETWEEN -90 AND 90),
    end_longitude DOUBLE PRECISION NOT NULL CHECK (end_longitude BETWEEN -180 AND 180),
    city TEXT NOT NULL,
    -- GeoJSON geometry (normally a LineString) keeps the base image free of a PostGIS dependency.
    geometry JSONB NOT NULL,
    free_flow_speed DOUBLE PRECISION CHECK (free_flow_speed IS NULL OR free_flow_speed > 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS traffic_events (
    event_id TEXT NOT NULL,
    road_id TEXT NOT NULL REFERENCES road_segments(road_id),
    timestamp TIMESTAMPTZ NOT NULL,
    latitude DOUBLE PRECISION NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    longitude DOUBLE PRECISION NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    vehicle_count INTEGER NOT NULL CHECK (vehicle_count >= 0),
    average_speed DOUBLE PRECISION NOT NULL CHECK (average_speed >= 0),
    traffic_density DOUBLE PRECISION CHECK (traffic_density IS NULL OR traffic_density >= 0),
    source TEXT NOT NULL DEFAULT 'simulator',
    PRIMARY KEY (event_id, timestamp)
);
SELECT create_hypertable('traffic_events', 'timestamp', if_not_exists => TRUE, migrate_data => TRUE);
CREATE INDEX IF NOT EXISTS traffic_events_road_time_idx ON traffic_events (road_id, timestamp DESC);

CREATE TABLE IF NOT EXISTS traffic_aggregates (
    aggregate_id TEXT NOT NULL,
    road_id TEXT NOT NULL REFERENCES road_segments(road_id),
    time_window_start TIMESTAMPTZ NOT NULL,
    time_window_end TIMESTAMPTZ NOT NULL,
    average_speed DOUBLE PRECISION NOT NULL CHECK (average_speed >= 0),
    total_vehicle_count BIGINT NOT NULL CHECK (total_vehicle_count >= 0),
    traffic_density DOUBLE PRECISION NOT NULL CHECK (traffic_density >= 0),
    congestion_level TEXT NOT NULL CHECK (congestion_level IN ('green', 'yellow', 'red')),
    PRIMARY KEY (aggregate_id, time_window_start),
    CHECK (time_window_end > time_window_start)
);
SELECT create_hypertable('traffic_aggregates', 'time_window_start', if_not_exists => TRUE, migrate_data => TRUE);
CREATE INDEX IF NOT EXISTS traffic_aggregates_road_time_idx ON traffic_aggregates (road_id, time_window_start DESC);

CREATE TABLE IF NOT EXISTS congestion_predictions (
    prediction_id TEXT PRIMARY KEY,
    road_id TEXT NOT NULL REFERENCES road_segments(road_id),
    prediction_timestamp TIMESTAMPTZ NOT NULL,
    forecast_timestamp TIMESTAMPTZ NOT NULL,
    predicted_speed DOUBLE PRECISION NOT NULL CHECK (predicted_speed >= 0),
    predicted_vehicle_count BIGINT NOT NULL CHECK (predicted_vehicle_count >= 0),
    predicted_congestion_level TEXT NOT NULL CHECK (predicted_congestion_level IN ('green', 'yellow', 'red')),
    model_version TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS congestion_predictions_road_forecast_idx ON congestion_predictions (road_id, forecast_timestamp DESC);

CREATE TABLE IF NOT EXISTS weather_data (
    weather_id TEXT PRIMARY KEY,
    location TEXT NOT NULL,
    timestamp TIMESTAMPTZ NOT NULL,
    temperature DOUBLE PRECISION,
    humidity DOUBLE PRECISION CHECK (humidity IS NULL OR humidity BETWEEN 0 AND 100),
    rainfall DOUBLE PRECISION CHECK (rainfall IS NULL OR rainfall >= 0),
    weather_condition TEXT
);
CREATE INDEX IF NOT EXISTS weather_data_location_time_idx ON weather_data (location, timestamp DESC);

CREATE TABLE IF NOT EXISTS users (
    user_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    username TEXT NOT NULL UNIQUE,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'viewer' CHECK (role IN ('admin', 'operator', 'viewer')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS alerts (
    alert_id TEXT PRIMARY KEY,
    road_id TEXT NOT NULL REFERENCES road_segments(road_id),
    alert_type TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('low', 'moderate', 'high', 'critical')),
    message TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'acknowledged', 'resolved'))
);
CREATE INDEX IF NOT EXISTS alerts_created_status_idx ON alerts (created_at DESC, status);
