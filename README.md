# Real-Time Traffic Analytics

Phase 2 foundation for a modular traffic analytics platform. The compose stack provides TimescaleDB, Redis, MinIO, a Go/Gin API health service, and a Next.js App Router shell. The optional simulator profile imports bounded OpenStreetMap road geometry, runs SUMO GPS simulations, ingests weather, and normalizes historical traffic CSV or Parquet into a local JSONL outbox. Kafka/Spark processing, ML, and the operational dashboard modules follow in later phases.

## Start locally

1. Copy `.env.example` to `.env` and change the local credentials if needed.
2. Run `docker compose -f infra/docker-compose.yml up --build`.
3. Open the web shell at <http://localhost:3000> and the API health endpoint at <http://localhost:8080/api/health>.
4. MinIO console: <http://localhost:9001>. The `traffic-archives` bucket is created by the bootstrap container.

The database migrations run automatically on the first database initialization. To apply them manually to an existing database, run:

```sh
docker compose -f infra/docker-compose.yml exec -T postgres psql -U traffic -d traffic < infra/postgres/migrations/0001_initial_schema.sql
docker compose -f infra/docker-compose.yml exec -T postgres psql -U traffic -d traffic < infra/postgres/migrations/0002_weather_source.sql
```

The default credentials in `.env.example` are for local development only. Never use them in a deployed environment. Database data, Redis data, and MinIO objects persist in named Docker volumes.

## Repository layout

```text
apps/web/                         Next.js App Router dashboard shell
services/api-gateway/             Go/Gin API foundation
services/simulator/                OSM, SUMO, weather, and historical data tools
infra/docker-compose.yml          Local development stack
infra/postgres/migrations/        Idempotent database schema migrations
```

## Phase 2 simulator

The simulator does not start during the normal stack startup. Run a command with the `phase2` profile when you want to import data or generate events:

```sh
docker compose -f infra/docker-compose.yml --profile phase2 run --rm simulator osm-import
docker compose -f infra/docker-compose.yml --profile phase2 run --rm simulator simulate
docker compose -f infra/docker-compose.yml --profile phase2 run --rm simulator weather-current
docker compose -f infra/docker-compose.yml --profile phase2 run --rm simulator weather-history --start 2026-12-01 --end 2026-12-07
```

Place historical CSV or Parquet files under `data/imports/` and load them with `docker compose -f infra/docker-compose.yml --profile phase2 run --rm simulator load-history /imports/traffic.csv`. The persistent simulator outbox is in the `simulator-data` Docker volume at `/data/outbox/traffic.raw.jsonl`. Adjust the region and bounded OSM box in `.env`. OSM provides road geometry and metadata, not live traffic speeds. SUMO samples and mock weather are labeled as such. See [the simulator guide](services/simulator/README.md) for details and attribution.

## Current API

- `GET /api/health` — process liveness response.

Traffic routes will be added with the corresponding storage and streaming phases. The frontend calls the Go gateway only; it does not connect to internal processing services.
