"""Publish simulator JSONL outbox records to Kafka topic traffic.raw."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from kafka import KafkaProducer


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jsonl", nargs="?", type=Path, default=Path("/data/outbox/traffic.raw.jsonl"))
    args = parser.parse_args()
    if not args.jsonl.is_file():
        parser.error(f"JSONL outbox not found: {args.jsonl}; run the simulator first")
    producer = KafkaProducer(
        bootstrap_servers=os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092"),
        value_serializer=lambda value: json.dumps(value, separators=(",", ":")).encode("utf-8"),
        key_serializer=lambda value: value.encode("utf-8"), acks="all", retries=10,
        max_in_flight_requests_per_connection=1,
    )
    sent = rejected = 0
    try:
        with args.jsonl.open("r", encoding="utf-8") as stream:
            for line_number, line in enumerate(stream, start=1):
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                    if not record.get("event_id") or not record.get("road_id"):
                        raise ValueError("event_id and road_id are required")
                    producer.send("traffic.raw", key=record["road_id"], value=record)
                    sent += 1
                except (json.JSONDecodeError, ValueError) as exc:
                    print(f"Skipping outbox line {line_number}: {exc}", file=sys.stderr)
                    rejected += 1
        producer.flush(timeout=60)
    finally:
        producer.close()
    print(f"Published {sent} raw events; skipped {rejected} invalid lines")
    return 0 if sent else 1


if __name__ == "__main__":
    raise SystemExit(main())
