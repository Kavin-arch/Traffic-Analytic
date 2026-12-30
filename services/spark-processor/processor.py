"""Kafka-backed Spark Structured Streaming validation and congestion aggregation."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from datetime import datetime, timezone

from pyspark.sql import SparkSession, functions as F, types as T

LOG = logging.getLogger("traffic.spark")
EVENT_SCHEMA = T.StructType([
    T.StructField("event_id", T.StringType()),
    T.StructField("road_id", T.StringType()),
    T.StructField("latitude", T.DoubleType()),
    T.StructField("longitude", T.DoubleType()),
    T.StructField("vehicle_count", T.IntegerType()),
    T.StructField("average_speed", T.DoubleType()),
    T.StructField("timestamp", T.TimestampType()),
    T.StructField("source", T.StringType()),
])


def _db_connection():
    import psycopg

    return psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "postgres"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        dbname=os.getenv("POSTGRES_DB", "traffic"),
        user=os.getenv("POSTGRES_USER", "traffic"),
        password=os.getenv("POSTGRES_PASSWORD", "traffic_dev_only"),
        connect_timeout=10,
    )


def _send_records(topic: str, records: list[dict]) -> None:
    if not records:
        return
    from kafka import KafkaProducer

    producer = KafkaProducer(
        bootstrap_servers=os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092"),
        value_serializer=lambda value: json.dumps(value, separators=(",", ":")).encode("utf-8"),
        key_serializer=lambda value: value.encode("utf-8"),
        acks="all",
        retries=10,
        max_in_flight_requests_per_connection=1,
    )
    try:
        for record in records:
            producer.send(topic, key=str(record.get("road_id") or record.get("event_id")), value=record)
        producer.flush(timeout=30)
    finally:
        producer.close()


def _validated_batch(batch, _batch_id: int) -> None:
    records = [json.loads(row) for row in batch.toJSON().collect()]
    if not records:
        return
    _send_records("traffic.validated", records)
    with _db_connection() as connection:
        with connection.cursor() as cursor:
            cursor.executemany(
                """INSERT INTO traffic_events
                   (event_id, road_id, timestamp, latitude, longitude, vehicle_count, average_speed, source)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (event_id, timestamp) DO NOTHING""",
                [(r["event_id"], r["road_id"], r["timestamp"], r["latitude"], r["longitude"],
                  r["vehicle_count"], r["average_speed"], r.get("source") or "unknown") for r in records],
            )


def _aggregate_batch(batch, _batch_id: int) -> None:
    records = [row.asDict(recursive=True) for row in batch.collect()]
    if not records:
        return
    now = datetime.now(timezone.utc)
    processed, alerts, rows = [], [], []
    for item in records:
        start = item["window"]["start"]
        end = item["window"]["end"]
        speed = float(item["average_speed"])
        count = int(item["total_vehicle_count"])
        level = "red" if speed < 15 else "yellow" if speed < 30 else "green"
        road_id = item["road_id"]
        identity = f"{road_id}|{start.isoformat()}"
        aggregate_id = "AGG-" + hashlib.sha256(identity.encode()).hexdigest()[:24]
        message = {
            "aggregate_id": aggregate_id,
            "road_id": road_id,
            "window_start": start.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
            "window_end": end.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
            "average_speed": round(speed, 3),
            "total_vehicle_count": count,
            "traffic_density": round(count / max((end - start).total_seconds() / 60, 1), 3),
            "congestion_level": level,
        }
        processed.append(message)
        rows.append((aggregate_id, road_id, start, end, speed, count, message["traffic_density"], level))
        if level in {"yellow", "red"}:
            alerts.append({
                "alert_id": aggregate_id,
                "road_id": road_id,
                "alert_type": "congestion",
                "severity": "high" if level == "red" else "moderate",
                "message": f"{level.title()} congestion: average speed {speed:.1f} km/h",
                "created_at": now.isoformat().replace("+00:00", "Z"),
                "status": "open",
            })
    _send_records("traffic.processed", processed)
    _send_records("traffic.alerts", alerts)
    with _db_connection() as connection:
        with connection.cursor() as cursor:
            cursor.executemany(
                """INSERT INTO traffic_aggregates
                   (aggregate_id, road_id, time_window_start, time_window_end, average_speed,
                    total_vehicle_count, traffic_density, congestion_level)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (aggregate_id, time_window_start) DO NOTHING""", rows,
            )
            cursor.executemany(
                """INSERT INTO alerts (alert_id, road_id, alert_type, severity, message, created_at)
                   VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (alert_id) DO NOTHING""",
                [(a["alert_id"], a["road_id"], a["alert_type"], a["severity"], a["message"], now) for a in alerts],
            )


def _valid_events(parsed):
    return parsed.where(
        F.col("event_id").isNotNull() & (F.length(F.trim("event_id")) > 0)
        & F.col("road_id").isNotNull() & (F.length(F.trim("road_id")) > 0)
        & F.col("timestamp").isNotNull()
        & F.col("latitude").between(-90, 90) & F.col("longitude").between(-180, 180)
        & (F.col("vehicle_count") >= 0) & (F.col("average_speed") >= 0)
        & (~F.isnan("latitude")) & (~F.isnan("longitude")) & (~F.isnan("average_speed"))
    )


def main() -> None:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    brokers = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092")
    checkpoints = os.getenv("SPARK_CHECKPOINT_DIR", "/checkpoints")
    connector = os.getenv("SPARK_KAFKA_CONNECTOR", "org.apache.spark:spark-sql-kafka-0-10_2.12:3.5.6")
    max_offsets = max(1, int(os.getenv("SPARK_MAX_OFFSETS_PER_TRIGGER", "10000")))
    spark = (SparkSession.builder.appName("traffic-congestion-stream")
             .config("spark.jars.packages", connector)
             .config("spark.sql.shuffle.partitions", "3")
             .config("spark.sql.session.timeZone", "UTC")
             .getOrCreate())
    spark.sparkContext.setLogLevel("WARN")
    raw = (spark.readStream.format("kafka").option("kafka.bootstrap.servers", brokers)
           .option("subscribe", "traffic.raw").option("startingOffsets", "earliest")
           .option("failOnDataLoss", "false").option("maxOffsetsPerTrigger", max_offsets).load())
    parsed = raw.select(F.from_json(F.col("value").cast("string"), EVENT_SCHEMA).alias("event")).select("event.*")
    valid = _valid_events(parsed)
    valid_query = (valid.writeStream.outputMode("append").foreachBatch(_validated_batch)
                   .option("checkpointLocation", f"{checkpoints}/validated").start())
    deduplicated = (valid.withWatermark("timestamp", "2 minutes")
                    .dropDuplicates(["event_id", "timestamp"]))
    aggregates = (deduplicated
                  .groupBy(F.window("timestamp", "1 minute"), "road_id")
                  .agg(F.avg("average_speed").alias("average_speed"),
                       F.sum("vehicle_count").cast("long").alias("total_vehicle_count")))
    aggregate_query = (aggregates.writeStream.outputMode("append").foreachBatch(_aggregate_batch)
                       .option("checkpointLocation", f"{checkpoints}/aggregates").start())
    LOG.info("Spark streaming online: Kafka %s, source topic traffic.raw, max offsets per trigger %d", brokers, max_offsets)
    spark.streams.awaitAnyTermination()


if __name__ == "__main__":
    main()
