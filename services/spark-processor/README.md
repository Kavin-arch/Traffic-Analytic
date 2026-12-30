# Kafka and Spark processor

This Phase 3 service bridges the Phase 2 JSONL outbox into Kafka and runs Spark Structured Streaming against `traffic.raw`.

## Start the stream

From the repository root, start Spark with its dependencies. Compose starts the Kafka broker, waits until it is healthy, creates the configured topics, and waits for PostgreSQL:

```powershell
docker compose --env-file .env -f infra/docker-compose.yml --profile phase3 up -d spark-processor
```

Publish the simulator outbox to Kafka:

```powershell
docker compose --env-file .env -f infra/docker-compose.yml --profile phase3 run --rm --entrypoint python spark-processor /app/publisher.py
```

The publisher reads `/data/outbox/traffic.raw.jsonl` from the shared simulator volume and sends each valid JSON record to `traffic.raw`. It may be run after additional simulation or history loads; it currently replays the complete outbox on each invocation. The validation database sink ignores duplicate `(event_id, timestamp)` keys, and the aggregation stream deduplicates those same keys within its two-minute event-time watermark.

For the optional Phase 7 continuous demo, Compose runs the publisher with `--follow`. It starts at the current outbox end, then sends newly appended complete JSONL records. A persistent byte offset is committed only after Kafka acknowledges each record, allowing safe resume after a restart without replaying the old history file.

## Stream behavior

- `traffic.raw`: canonical events from SUMO or historical data.
- `traffic.validated`: events with required IDs, timestamps, numeric values, and WGS84 coordinates.
- `traffic.processed`: one-minute road aggregates with mean speed, summed vehicle counts, and congestion level.
- `traffic.alerts`: yellow/red speed-threshold congestion alerts.
- `traffic.predictions`: reserved for the ML phase.

Accepted events and aggregates are written to `traffic_events` and `traffic_aggregates`; generated alerts are inserted into `alerts`. The local rule marks average speed below 15 km/h red and below 30 km/h yellow. `traffic_density` in this phase is a simple vehicle-count-per-minute proxy, not a calibrated vehicles-per-kilometer measure. The aggregate outputs use a two-minute event-time watermark and one-minute tumbling windows.

Spark checkpoint files persist in the `spark-checkpoints` volume. Keep that volume when restarting the stream. Resetting it causes Spark to consume Kafka offsets from the beginning; database primary keys prevent duplicate rows for stored event/aggregate IDs, although Kafka topic records can be replayed.

The bundled Kafka broker is a single-node development configuration with replication factor 1 and plaintext listeners. Do not expose it to untrusted networks or use it as a production HA deployment.

Spark caps each Kafka micro-batch at `SPARK_MAX_OFFSETS_PER_TRIGGER` records (default 10,000) to keep driver-side batch collection bounded. Lower the value on memory-constrained machines; raising it increases per-batch memory use.
