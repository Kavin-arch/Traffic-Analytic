"""Publish simulator JSONL outbox records to Kafka topic traffic.raw."""

from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import sys
import threading
import time
from pathlib import Path

from kafka import KafkaProducer

LOG = logging.getLogger("traffic.publisher")


def _save_offset(path: Path, offset: int) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(str(offset), encoding="ascii")
    os.replace(temporary, path)


def _follow_outbox(producer: KafkaProducer, source: Path, offset_path: Path, stop: threading.Event) -> int:
    sent = rejected = 0
    while not stop.is_set():
        if not source.exists():
            stop.wait(0.5)
            continue
        if offset_path.exists():
            try:
                offset = int(offset_path.read_text(encoding="ascii").strip())
            except (OSError, ValueError):
                LOG.warning("Invalid publisher offset; starting at end of current outbox")
                offset = source.stat().st_size
                _save_offset(offset_path, offset)
        else:
            # A new live stream sends newly generated records only. Historical replay stays an explicit one-shot action.
            offset = source.stat().st_size
            _save_offset(offset_path, offset)
            LOG.info("Starting at outbox end (%d bytes); waiting for new live events", offset)
        size = source.stat().st_size
        if offset > size:
            LOG.warning("Outbox became shorter than the saved offset; resuming at its current end")
            offset = size
            _save_offset(offset_path, offset)
        with source.open("rb") as stream:
            stream.seek(offset)
            while not stop.is_set():
                position = stream.tell()
                line = stream.readline()
                if not line:
                    stop.wait(0.25)
                    continue
                if not line.endswith(b"\n"):
                    stream.seek(position)
                    stop.wait(0.1)
                    continue
                try:
                    record = json.loads(line)
                    if not record.get("event_id") or not record.get("road_id"):
                        raise ValueError("event_id and road_id are required")
                    producer.send("traffic.raw", key=record["road_id"], value=record).get(timeout=30)
                    sent += 1
                    _save_offset(offset_path, stream.tell())
                    if sent % 100 == 0:
                        LOG.info("Published %d live events", sent)
                except (json.JSONDecodeError, UnicodeDecodeError, AttributeError, ValueError) as exc:
                    LOG.warning("Skipping invalid live outbox record: %s", exc)
                    rejected += 1
                    _save_offset(offset_path, stream.tell())
                except Exception:
                    # Do not advance the offset when Kafka did not acknowledge the record.
                    stream.seek(position)
                    LOG.exception("Could not publish live event; retrying shortly")
                    stop.wait(2)
        if stop.is_set():
            break
    LOG.info("Live publisher stopped; sent=%d rejected=%d", sent, rejected)
    return sent


def main() -> int:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jsonl", nargs="?", type=Path, default=Path("/data/outbox/traffic.raw.jsonl"))
    parser.add_argument("--follow", action="store_true", help="publish newly appended lines continuously")
    parser.add_argument("--offset-file", type=Path, default=Path("/publisher-state/outbox.offset"), help="persistent file offset for --follow mode")
    args = parser.parse_args()
    if not args.follow and not args.jsonl.is_file():
        parser.error(f"JSONL outbox not found: {args.jsonl}; run the simulator first")
    producer = KafkaProducer(
        bootstrap_servers=os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092"),
        value_serializer=lambda value: json.dumps(value, separators=(",", ":")).encode("utf-8"),
        key_serializer=lambda value: value.encode("utf-8"), acks="all", retries=10,
        max_in_flight_requests_per_connection=1,
    )
    sent = rejected = 0
    stop = threading.Event()
    previous_handlers = {}
    for signum in (signal.SIGINT, signal.SIGTERM):
        previous_handlers[signum] = signal.signal(signum, lambda *_: stop.set())
    try:
        if args.follow:
            args.offset_file.parent.mkdir(parents=True, exist_ok=True)
            _follow_outbox(producer, args.jsonl, args.offset_file, stop)
            return 0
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
        producer.flush(timeout=30)
        producer.close(timeout=30)
        for signum, handler in previous_handlers.items():
            signal.signal(signum, handler)
    print(f"Published {sent} raw events; skipped {rejected} invalid lines")
    return 0 if sent else 1


if __name__ == "__main__":
    raise SystemExit(main())
