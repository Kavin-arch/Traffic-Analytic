# Real-Time Traffic Analytics

An end-to-end, locally deployable traffic analytics platform. The stack provides TimescaleDB, Redis, MinIO, a Go/Gin API, and a Next.js operations dashboard. Optional profiles provide OSM/SUMO simulation, Kafka/Spark streaming, XGBoost/FastAPI congestion prediction, and Prometheus/Grafana observability.

## Start locally

1. Copy `.env.example` to `.env` and change the local credentials if needed.
2. Run `docker compose --env-file .env -f infra/docker-compose.yml up --build`.
3. Open the dashboard at <http://localhost:3000> and the API health endpoint at the configured API port (default: <http://localhost:8080/api/health>).
4. MinIO console: <http://localhost:9001>. The `traffic-archives` bucket is created by the bootstrap container.

The database migrations run automatically on the first database initialization. To apply them manually to an existing database, run:

```sh
Get-Content -Raw infra/postgres/migrations/0001_initial_schema.sql | docker compose --env-file .env -f infra/docker-compose.yml exec -T postgres psql -v ON_ERROR_STOP=1 -U traffic -d traffic
Get-Content -Raw infra/postgres/migrations/0002_weather_source.sql | docker compose --env-file .env -f infra/docker-compose.yml exec -T postgres psql -v ON_ERROR_STOP=1 -U traffic -d traffic
Get-Content -Raw infra/postgres/migrations/0003_traffic_source_index.sql | docker compose --env-file .env -f infra/docker-compose.yml exec -T postgres psql -v ON_ERROR_STOP=1 -U traffic -d traffic
```

The default credentials in `.env.example` are for local development only. Never use them in a deployed environment. Database data, Redis data, and MinIO objects persist in named Docker volumes.

## Repository layout

```text
apps/web/                         Next.js live dashboard with road map and analytics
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
docker compose --env-file .env -f infra/docker-compose.yml --profile phase2 run --rm simulator archive-history --start 2026-12-01 --end 2026-12-07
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

## Phase 6 web dashboard

The Next.js dashboard reads road geometry, latest traffic, open alerts, predictions, and per-road history from the Go gateway. It renders an interactive MapLibre road map, fresh-event KPI cards, a selected-road speed chart (Apache ECharts), prediction and alert panels, and a responsive operations layout. The dashboard refreshes from REST endpoints and invalidates cached traffic and alert data when gateway WebSocket events arrive. It falls back to timed polling if the stream is unavailable. Event-source filtering keeps multiple ingestion feeds separate, and freshness labels describe stored events rather than assuming simulator events are live provider observations.

Rebuild and start it after pulling changes:

```powershell
docker compose --env-file .env -f infra/docker-compose.yml up -d --build web
```

The browser uses `NEXT_PUBLIC_API_BASE_URL` from `.env` and the gateway permits the configured `CORS_ALLOWED_ORIGINS` (default `http://localhost:3000`). For hosted deployments, set those values to the public dashboard and API addresses. MapLibre renders imported OSM road geometry directly and does not fetch third-party map tiles.

## Phase 7 continuous traffic stream (simulated)

This optional profile runs SUMO paced to wall-clock time, tails newly appended simulator events into Kafka with a persistent publisher offset, and feeds the existing Spark Structured Streaming job. It keeps the dashboard fresh for an end-to-end demonstration; the events are still simulated traffic, not observations from actual Salem roads. Run `osm-import` first if `/data/osm/region.net.xml` has not been created.

Set `KAFKA_BOOTSTRAP_SERVERS=kafka:9092` in the local `.env` so the API gateway can push processed Kafka updates over its WebSocket, then start the profile:

```powershell
docker compose --env-file .env -f infra/docker-compose.yml --profile phase7 up -d --build api-gateway spark-processor traffic-publisher simulator-live
```

The simulator emits road samples every `SAMPLE_INTERVAL_SECONDS` (default 5) and restarts each `SIMULATION_DURATION_SECONDS` run. The dashboard still refreshes from the API as a fallback. Stop the stream when it is not needed to free CPU and memory:

```powershell
docker compose --env-file .env -f infra/docker-compose.yml --profile phase7 stop simulator-live traffic-publisher spark-processor kafka
```

This local profile proves continuous event ingestion and UI freshness. Real-world live speeds require an authorized traffic provider or consented GPS sources; add a source adapter before treating the values as real traffic.

## API integration

The web app connects to the Go gateway only. Its primary reads are `GET /api/roads`, `/api/traffic/sources`, `/api/traffic/latest`, `/api/traffic/history`, `/api/alerts`, and `/api/predictions`; latest and history traffic can be filtered by source. The gateway health endpoint is `GET /api/health`.

## Phase 8 observability and release workflow

The API exposes Prometheus metrics at `/metrics`: request totals and latency histograms grouped by bounded route templates, plus Go heap and goroutine gauges. Start the optional monitoring profile with the API:

```powershell
docker compose --env-file .env -f infra/docker-compose.yml --profile observability up -d api-gateway prometheus grafana
```

Prometheus is available at <http://localhost:9090>; Grafana is at <http://localhost:3001>. Grafana provisions a Prometheus source and a starter traffic operations dashboard automatically. Change `GRAFANA_ADMIN_PASSWORD` before sharing a host. Prometheus retains 15 days of local metrics in a named volume. This monitoring profile currently scrapes the API gateway; it does not claim Kafka, Spark, database, host, or ML service metrics.

The GitHub Actions workflow builds the frontend and API, checks Python source syntax, and validates the Compose file on pushes and pull requests. Local Docker Compose remains the supported full-stack runtime. With Docker unavailable, the frontend can still run with `cd apps/web; npm ci; npm run dev`, but the dashboard needs a reachable API gateway and its PostgreSQL/Redis dependencies.

Before a public deployment, configure strong credentials and HTTPS, restrict database/Redis/Kafka ports to private networks, configure CORS for the exact frontend origin, set the TomTom key as a deployment secret, and provision persistent managed storage. The included Compose topology is for local development and single-host demonstrations, not a highly available production deployment. A public cloud deployment still requires a target account, secrets, and infrastructure decisions; this repository does not silently publish services.
