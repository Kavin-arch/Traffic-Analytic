from __future__ import annotations

from contextlib import contextmanager

import psycopg

from ml_service.settings import settings


@contextmanager
def connection():
    conn = psycopg.connect(
        host=settings.database_host,
        port=settings.database_port,
        dbname=settings.database_name,
        user=settings.database_user,
        password=settings.database_password,
        connect_timeout=10,
    )
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def aggregate_history():
    import pandas as pd

    with connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """SELECT road_id, time_window_start, time_window_end, average_speed,
                          total_vehicle_count, traffic_density
                   FROM traffic_aggregates ORDER BY time_window_start, road_id"""
            )
            return pd.DataFrame(cursor.fetchall(), columns=[column.name for column in cursor.description])


def latest_aggregates(road_id: str | None = None):
    import pandas as pd

    sql = """WITH latest_time AS (
                 SELECT MAX(time_window_start) AS value FROM traffic_aggregates
              )
              SELECT DISTINCT ON (road_id) road_id, time_window_start, time_window_end,
                     average_speed, total_vehicle_count, traffic_density
              FROM traffic_aggregates
              WHERE time_window_start >= (SELECT value - INTERVAL '5 minutes' FROM latest_time)"""
    params = None
    if road_id:
        sql += " AND road_id = %s"
        params = (road_id,)
    sql += " ORDER BY road_id, time_window_start DESC"
    with connection() as conn:
        with conn.cursor() as cursor:
            cursor.execute(sql, params)
            return pd.DataFrame(cursor.fetchall(), columns=[column.name for column in cursor.description])


def store_prediction(record: dict) -> None:
    with connection() as conn, conn.cursor() as cursor:
        cursor.execute(
            """INSERT INTO congestion_predictions
               (prediction_id, road_id, prediction_timestamp, forecast_timestamp, predicted_speed,
                predicted_vehicle_count, predicted_congestion_level, model_version)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (prediction_id) DO NOTHING""",
            (record["prediction_id"], record["road_id"], record["prediction_timestamp"],
             record["forecast_timestamp"], record["predicted_speed"], record["predicted_vehicle_count"],
             record["predicted_congestion_level"], record["model_version"]),
        )
