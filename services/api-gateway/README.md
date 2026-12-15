# API gateway

The Go/Gin gateway exposes road, traffic, alert, prediction, login, and ML training routes. It reads PostgreSQL through pgx, caches the latest traffic response in Redis, and can broadcast Kafka `traffic.processed` and `traffic.alerts` events over WebSocket. The WebSocket consumer starts only when `KAFKA_BOOTSTRAP_SERVERS` is set.

## Local credentials

Compose can bootstrap a local admin on startup using `API_BOOTSTRAP_ADMIN_USERNAME`, `API_BOOTSTRAP_ADMIN_PASSWORD`, and `API_BOOTSTRAP_ADMIN_EMAIL`. They are development defaults in `.env.example`; change them before deployment. The API signs eight-hour HS256 JWTs using `JWT_SECRET` and requires `admin` for model training and `operator` or `admin` to acknowledge/resolve alerts. Read endpoints remain available without a token.

## REST API

- `POST /api/auth/token` — exchange username/password for a bearer token.
- `GET /api/roads?city=...&limit=100` — road metadata and GeoJSON.
- `GET /api/traffic/latest?road_id=...` — latest observation per road, cached briefly in Redis.
- `GET /api/traffic/history?road_id=...&from=...&to=...` — event history; timestamps use RFC3339.
- `GET /api/alerts?status=open` and `POST /api/alerts/{id}/acknowledge|resolve` — inspect and transition alerts.
- `GET /api/predictions?road_id=...` — persisted forecasts.
- `POST /api/ml/train` — admin-only proxy to the internal ML service.
- `GET /api/ws` — live JSON messages with `topic` and `data` fields for processed aggregates and alerts.

See `openapi.yaml` for the contract. `/api/health` checks process liveness; `/api/health/ready` checks PostgreSQL and Redis. Add `KAFKA_BOOTSTRAP_SERVERS=kafka:9092` to `.env` to enable the live WebSocket consumer when running the Phase 3 broker.
