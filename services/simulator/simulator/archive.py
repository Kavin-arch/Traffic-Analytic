"""Export bounded daily traffic partitions from TimescaleDB to S3-compatible storage."""

from __future__ import annotations

import logging
import os
import tempfile
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

from simulator.config import Settings

LOG = logging.getLogger(__name__)
BATCH_SIZE = 5_000
TABLES = {
    "traffic_events": """SELECT event_id, road_id, timestamp, latitude, longitude,
                              vehicle_count, average_speed, traffic_density, source
                       FROM traffic_events WHERE timestamp >= %s AND timestamp < %s
                       ORDER BY timestamp, road_id""",
    "traffic_aggregates": """SELECT aggregate_id, road_id, time_window_start, time_window_end,
                                   average_speed, total_vehicle_count, traffic_density, congestion_level
                            FROM traffic_aggregates WHERE time_window_start >= %s AND time_window_start < %s
                            ORDER BY time_window_start, road_id""",
}


def archive_history(settings: Settings, start: date, end: date, table: str = "all") -> tuple[int, int]:
    """Write one Parquet object per UTC day and table; never delete source rows."""
    if not settings.database_enabled:
        raise ValueError("Database settings are required to archive traffic history")
    if end < start:
        raise ValueError("end date must be on or after start date")
    if (end - start).days > 366:
        raise ValueError("archive range is limited to 367 calendar days per run")
    selected = tuple(TABLES) if table == "all" else (table,)
    if any(name not in TABLES for name in selected):
        raise ValueError("table must be all, traffic_events, or traffic_aggregates")

    try:
        import boto3
        import pyarrow as pa
        import pyarrow.parquet as pq
        import psycopg
    except ImportError as exc:
        raise RuntimeError("Archiving requires simulator dependencies, including boto3 and pyarrow") from exc

    endpoint = os.getenv("S3_ENDPOINT_URL", "http://minio:9000").strip()
    bucket = os.getenv("S3_BUCKET", "traffic-archives").strip()
    access_key = os.getenv("S3_ACCESS_KEY", "").strip()
    secret_key = os.getenv("S3_SECRET_KEY", "")
    if not bucket or not access_key or not secret_key:
        raise ValueError("S3_BUCKET, S3_ACCESS_KEY, and S3_SECRET_KEY must be configured")
    client = boto3.client(
        "s3", endpoint_url=endpoint, region_name=os.getenv("AWS_DEFAULT_REGION", "us-east-1"),
        aws_access_key_id=access_key, aws_secret_access_key=secret_key,
    )
    total_rows = total_objects = 0
    current = start
    while current <= end:
        lower = datetime.combine(current, time.min, tzinfo=timezone.utc)
        upper = lower + timedelta(days=1)
        for name in selected:
            with tempfile.TemporaryDirectory(prefix="traffic-archive-") as temp_dir:
                output = Path(temp_dir) / f"{name}.parquet"
                rows_written = _write_partition(psycopg, pa, pq, settings, name, lower, upper, output)
                if not rows_written:
                    continue
                key = f"{name}/year={current:%Y}/month={current:%m}/day={current:%d}/{name}-{current:%Y%m%d}.parquet"
                client.upload_file(str(output), bucket, key, ExtraArgs={"ContentType": "application/vnd.apache.parquet"})
                LOG.info("Archived %d %s rows to s3://%s/%s", rows_written, name, bucket, key)
                total_rows += rows_written
                total_objects += 1
        current += timedelta(days=1)
    return total_rows, total_objects


def _write_partition(
    psycopg: Any,
    pa: Any,
    pq: Any,
    settings: Settings,
    table: str,
    lower: datetime,
    upper: datetime,
    output: Path,
) -> int:
    schema = None
    count = 0
    with psycopg.connect(
        host=settings.db_host, port=settings.db_port, dbname=settings.db_name,
        user=settings.db_user, password=settings.db_password, connect_timeout=10,
    ) as connection:
        with connection.cursor(name=f"archive_{table}") as cursor:
            cursor.execute(TABLES[table], (lower, upper))
            names = [column.name for column in cursor.description]
            writer = None
            try:
                while rows := cursor.fetchmany(BATCH_SIZE):
                    records = [dict(zip(names, row)) for row in rows]
                    batch = pa.Table.from_pylist(records, schema=schema)
                    if schema is None:
                        schema = batch.schema
                        writer = pq.ParquetWriter(output, schema, compression="zstd")
                    writer.write_table(batch)
                    count += len(records)
            finally:
                if writer is not None:
                    writer.close()
    return count
