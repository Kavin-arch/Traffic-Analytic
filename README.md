# Real-Time Traffic Analytics

Phase 1 foundation for a modular traffic analytics platform. The current compose stack provides TimescaleDB, Redis, MinIO, a Go/Gin API health service, and a Next.js App Router shell. Later phases add simulation, Kafka/Spark processing, ML, and the operational dashboard modules.

## Start locally

1. Copy `.env.example` to `.env` and change the local credentials if needed.
2. Run `docker compose up --build`.
3. Open the web shell at <http://localhost:3000> and the API health endpoint at <http://localhost:8080/api/health>.
4. MinIO console: <http://localhost:9001>. The `traffic-archives` bucket is created by the bootstrap container.

The database migration runs automatically on the first database initialization. To apply it manually to an existing database, run:

```sh
docker compose exec -T postgres psql -U traffic -d traffic < infra/postgres/migrations/0001_initial_schema.sql
```

The default credentials in `.env.example` are for local development only. Never use them in a deployed environment. Database data, Redis data, and MinIO objects persist in named Docker volumes.

## Repository layout

```text
apps/web/                         Next.js App Router dashboard shell
services/api-gateway/             Go/Gin API foundation
infra/docker-compose.yml          Local development stack
infra/postgres/migrations/        Idempotent database schema migrations
```

## Current API

- `GET /api/health` — process liveness response.

Traffic routes will be added with the corresponding storage and streaming phases. The frontend calls the Go gateway only; it does not connect to internal processing services.
