"""Optional PostgreSQL sinks for road and weather source data."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator

from simulator.config import Settings


@contextmanager
def database(settings: Settings) -> Iterator[Any | None]:
    if not settings.database_enabled:
        yield None
        return
    try:
        import psycopg
    except ImportError as exc:
        raise RuntimeError("PostgreSQL writes require psycopg; install simulator dependencies") from exc
    connection = psycopg.connect(
        host=settings.db_host,
        port=settings.db_port,
        dbname=settings.db_name,
        user=settings.db_user,
        password=settings.db_password,
        connect_timeout=settings.request_timeout_seconds,
    )
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def upsert_roads(connection: Any, roads: list[dict[str, Any]]) -> int:
    if not roads:
        return 0
    from psycopg.types.json import Jsonb

    sql = """
        INSERT INTO road_segments (
            road_id, road_name, road_type, start_latitude, start_longitude,
            end_latitude, end_longitude, city, geometry, free_flow_speed
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (road_id) DO UPDATE SET
            road_name = EXCLUDED.road_name,
            road_type = EXCLUDED.road_type,
            start_latitude = EXCLUDED.start_latitude,
            start_longitude = EXCLUDED.start_longitude,
            end_latitude = EXCLUDED.end_latitude,
            end_longitude = EXCLUDED.end_longitude,
            city = EXCLUDED.city,
            geometry = EXCLUDED.geometry,
            free_flow_speed = EXCLUDED.free_flow_speed,
            updated_at = now()
    """
    values = [
        (
            road["road_id"], road["road_name"], road["road_type"],
            road["start_latitude"], road["start_longitude"],
            road["end_latitude"], road["end_longitude"], road["city"],
            Jsonb(road["geometry"]), road.get("free_flow_speed"),
        )
        for road in roads
    ]
    with connection.cursor() as cursor:
        cursor.executemany(sql, values)
    return len(values)


def upsert_weather(connection: Any, records: list[dict[str, Any]]) -> int:
    if not records:
        return 0
    sql = """
        INSERT INTO weather_data (
            weather_id, location, timestamp, temperature, humidity,
            rainfall, weather_condition, source
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (weather_id) DO UPDATE SET
            temperature = EXCLUDED.temperature,
            humidity = EXCLUDED.humidity,
            rainfall = EXCLUDED.rainfall,
            weather_condition = EXCLUDED.weather_condition,
            source = EXCLUDED.source
    """
    values = [
        (
            row["weather_id"], row["location"], row["timestamp"], row.get("temperature"),
            row.get("humidity"), row.get("rainfall"), row.get("weather_condition"), row["source"],
        )
        for row in records
    ]
    with connection.cursor() as cursor:
        cursor.executemany(sql, values)
    return len(values)
