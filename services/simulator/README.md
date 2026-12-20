# Traffic simulator and source ingestors

This service uses OpenStreetMap for road geometry and metadata, converts a bounded extract to a SUMO network, and writes simulation or historical traffic observations to a JSONL outbox. It also ingests current or historical weather. It never treats OSM as a live speed source.

## Run with Docker Compose

The service is behind the `phase2` profile, so a regular Phase 1 `docker compose up` does not make network calls or start a simulation.

```powershell
docker compose --env-file .env -f infra/docker-compose.yml --profile phase2 run --rm simulator osm-import
docker compose --env-file .env -f infra/docker-compose.yml --profile phase2 run --rm simulator simulate
docker compose --env-file .env -f infra/docker-compose.yml --profile phase2 run --rm simulator weather-current
docker compose --env-file .env -f infra/docker-compose.yml --profile phase2 run --rm simulator weather-history --start 2026-12-01 --end 2026-12-07
docker compose --env-file .env -f infra/docker-compose.yml --profile phase2 run --rm simulator load-history /imports/traffic.csv
```

The first command downloads OSM only when there is no fresh cached extract, converts it with `netconvert`, and upserts road segments into PostgreSQL. It requires the database to be healthy. You can supply an existing `.osm` or `.osm.xml` file with `osm-import --source /imports/region.osm.xml`. Put local input files under the repository's `data/imports/` directory; Compose mounts it read-only at `/imports`.

`simulate` uses the SUMO net from `SUMO_NET_FILE`, generates connected routes, runs TraCI, and appends five-second road-level GPS observations to `EVENT_OUTPUT`. Each record uses the canonical event fields and `source: "sumo"`. Events contain observed vehicle counts and average speeds from SUMO; they are not observations of real-world traffic.

`simulate-live` repeats SUMO sessions and paces simulation steps to wall-clock time. It appends and flushes each sample as it is generated so the Phase 7 Kafka publisher can consume it immediately. Stop it with Ctrl+C or `docker compose stop simulator-live`. It is a continuous simulated feed for end-to-end development, not a real-road traffic provider.

The dashboard also has an optional **TomTom flow** map overlay. Set `TOMTOM_API_KEY` in the local root `.env`, rebuild/restart the API gateway, then enable the overlay on the map. The gateway proxies and briefly caches transparent TomTom traffic-flow tiles, keeps the key server-side, restricts requests to the configured OSM bounding box, and caps upstream tile requests at 18,000 per UTC month using Redis. TomTom tiles display real-time speed flow; they do not provide vehicle counts and do not replace the simulated observations, metrics, or ML predictions. TomTom currently lists 20,000 free monthly requests for Flow Segment Data and 200,000 for flow tiles; monitor the account usage page. [Pricing](https://docs.tomtom.com/pricing) · [Raster Flow Tiles](https://docs.tomtom.com/traffic-api/documentation/tomtom-maps/v1/traffic-flow/raster-flow-tiles).

`weather-current` and `weather-history` use Open-Meteo when reachable. If it is unavailable, they use deterministic example records marked `source: "mock"` unless `--fallback error` is selected. Weather rows are written to PostgreSQL when `DB_HOST` is configured, or to `WEATHER_OUTPUT` otherwise.

`load-history` accepts CSV and Parquet. Required source columns are timestamp, road ID, latitude, longitude, vehicle count, and average speed; common aliases are recognized. Naive timestamps are interpreted as UTC. Speed defaults to km/h; use `--speed-unit mph` for miles per hour. Invalid rows are written to `historical-quarantine.jsonl` with a reason; accepted records are appended to the raw-event outbox.

Use `archive-history` to export persisted traffic events or one-minute aggregates to MinIO/S3 as compressed Parquet, one object per UTC day and table:

```powershell
docker compose --env-file .env -f infra/docker-compose.yml --profile phase2 run --rm simulator archive-history --start 2026-12-01 --end 2026-12-07
```

Set `S3_ENDPOINT_URL`, `MINIO_BUCKET`, `MINIO_ROOT_USER`, and `MINIO_ROOT_PASSWORD` for the target store. The local Compose defaults archive to `traffic-archives`. Object keys are deterministic, so rerunning a date replaces that day's object. The command reads in bounded batches, uploads only non-empty dates, limits each invocation to 367 calendar days, and never deletes PostgreSQL data. For production S3, use a dedicated least-privilege writer identity instead of MinIO root credentials.

## Region and data controls

Set `REGION_NAME`, `REGION_CITY`, `REGION_LATITUDE`, `REGION_LONGITUDE`, and `OSM_BBOX` in the root `.env`. Bounding boxes use `south,west,north,east` decimal degrees and are limited to 0.25° per side. The default Salem box is centered near `11.6643, 78.1460`.

OSM extracts are cached under `/data/osm` and reused for `OSM_CACHE_HOURS`. The downloader sets a descriptive User-Agent, applies a timeout, retries transient overload responses, and caps extracts at 64 MiB. Avoid frequent or large public Overpass queries; provide a local OSM extract for repeatable or larger imports.

OpenStreetMap data is © OpenStreetMap contributors and available under the Open Database License (ODbL). Preserve attribution when using or redistributing derived data. SUMO is distributed under EPL-2.0/GPL-2.0-or-later; see the [Eclipse SUMO project](https://github.com/eclipse-sumo/sumo).

## Phase boundary

The outbox is the boundary between this phase and the Kafka pipeline. Phase 3 will consume or publish these JSONL records to `traffic.raw`; this service does not pretend to publish to Kafka before that broker is configured. The file is in the persistent `simulator-data` volume at `/data/outbox/traffic.raw.jsonl`.
