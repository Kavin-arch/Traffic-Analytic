# Real-Time Traffic Analytics

Phase 5 foundation for a modular traffic analytics platform. The stack provides TimescaleDB, Redis, MinIO, a Go/Gin API, and a Next.js App Router shell. Optional phases provide OSM/SUMO simulation, Kafka/Spark streaming, and XGBoost/FastAPI congestion prediction.

## Start locally

1. Copy `.env.example` to `.env` and change the local credentials if needed.
2. Run `docker compose --env-file .env -f infra/docker-compose.yml up --build`.
3. Open the web shell at <http://localhost:3000> and the API health endpoint at <http://localhost:8080/api/health>.
4. MinIO console: <http://localhost:9001>. The `traffic-archives` bucket is created by the bootstrap container.

The database migrations run automatically on the first database initialization. To apply them manually to an existing database, run:

```sh
docker compose --env-file .env -f infra/docker-compose.yml exec -T postgres psql -U traffic -d traffic < infra/postgres/migrations/0001_initial_schema.sql
docker compose --env-file .env -f infra/docker-compose.yml exec -T postgres psql -U traffic -d traffic < infra/postgres/migrations/0002_weather_source.sql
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
docker compose --env-file .env -f infra/docker-compose.yml --profile phase2 run --rm simulator osm-import
docker compose --env-file .env -f infra/docker-compose.yml --profile phase2 run --rm simulator simulate
docker compose --env-file .env -f infra/docker-compose.yml --profile phase2 run --rm simulator weather-current
docker compose --env-file .env -f infra/docker-compose.yml --profile phase2 run --rm simulator weather-history --start 2026-12-01 --end 2026-12-07
```

Place historical CSV or Parquet files under `data/imports/` and load them with `docker compose --env-file .env -f infra/docker-compose.yml --profile phase2 run --rm simulator load-history /imports/traffic.csv`. The persistent simulator outbox is in the `simulator-data` Docker volume at `/data/outbox/traffic.raw.jsonl`. Adjust the region and bounded OSM box in `.env`. OSM provides road geometry and metadata, not live traffic speeds. SUMO samples and mock weather are labeled as such. See [the simulator guide](services/simulator/README.md) for details and attribution.

## Phase 3 Kafka and Spark streaming

After generating traffic events in Phase 2, start the streaming stack. Kafka initializes the five required topics; Spark validates `traffic.raw`, persists accepted events and one-minute road aggregates in TimescaleDB, and emits `traffic.validated`, `traffic.processed`, and `traffic.alerts` messages.

```powershell
docker compose --env-file .env -f infra/docker-compose.yml --profile phase3 up -d spark-processor
docker compose --env-file .env -f infra/docker-compose.yml --profile phase3 run --rm --entrypoint python spark-processor /app/publisher.py
```

The publisher sends the persisted simulator JSONL outbox to `traffic.raw`. The Spark checkpoint volume preserves streaming progress across container restarts. This local single-broker setup uses replication factor 1 and is intended for development; production deployments need broker redundancy and secured listeners. See [the streaming guide](services/spark-processor/README.md) for topic details and operation.

## Phase 4 ML service

Start the internal ML service after Phase 3 has created traffic aggregates:

```powershell
docker compose --env-file .env -f infra/docker-compose.yml --profile phase4 up -d ml-service
docker compose --env-file .env -f infra/docker-compose.yml --profile phase4 exec ml-service python -c "from ml_service.model import train_model; print(train_model())"
docker compose --env-file .env -f infra/docker-compose.yml --profile phase4 exec ml-service python -c "from ml_service.model import predict; print(predict())"
```

Training metrics, prediction persistence, model storage, and internal API details are in [the ML service guide](services/ml-service/README.md).

## Phase 5 API gateway

The Go API now exposes roads, latest/history traffic, alerts, and predictions; JWT login with role checks; alert acknowledgment/resolution; an admin-only training proxy; and a WebSocket for Kafka processed/alert events. Compose bootstraps a development admin using the `API_BOOTSTRAP_ADMIN_*` values in `.env`. Change these and `JWT_SECRET` before deployment. Read routes are public; mutation and model training routes require a bearer token. See [the gateway guide](services/api-gateway/README.md) and [OpenAPI contract](services/api-gateway/openapi.yaml).

## Current API

- `GET /api/health` — process liveness response.

Traffic routes will be added with the corresponding storage and streaming phases. The frontend calls the Go gateway only; it does not connect to internal processing services.
