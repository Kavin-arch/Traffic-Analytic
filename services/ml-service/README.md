# Traffic congestion ML service

FastAPI serves internal training and inference operations. XGBoost estimates next-step average speed and vehicle count from the current road aggregate, time features, and a road index. A chronological holdout reports MAE and RMSE; inference converts the speed estimate into the project's green/yellow/red congestion categories.

## Run

From the repository root, start the optional Phase 4 service. Compose also starts the Phase 3 Kafka broker/topic initializer and PostgreSQL dependencies:

```powershell
docker compose --env-file .env -f infra/docker-compose.yml --profile phase4 up -d ml-service
```

Train after Phase 3 has written enough aggregates (the service requires at least 50 same-road aggregate pairs, at least 40 training pairs, and at least 10 holdout pairs after keeping equal target timestamps together):

```powershell
docker compose --env-file .env -f infra/docker-compose.yml --profile phase4 exec ml-service python -c "from ml_service.model import train_model; print(train_model())"
```

Run inference for all roads with recent aggregates, or pass a road ID:

```powershell
docker compose --env-file .env -f infra/docker-compose.yml --profile phase4 exec ml-service python -c "from ml_service.model import predict; print(predict())"
docker compose --env-file .env -f infra/docker-compose.yml --profile phase4 exec ml-service python -c "from ml_service.model import predict; print(predict('osm-way-123'))"
```

FastAPI exposes `GET /health`, `GET /model`, `POST /train`, and `POST /predict?road_id=...` on the internal Compose network at `http://ml-service:8000`. It is not published on a host port. Inference only considers road aggregates within five event-time minutes of the latest aggregate in the database. Prediction responses are written to `congestion_predictions` and Kafka topic `traffic.predictions`. Model and metadata artifacts persist in the `ml-models` Docker volume.

The training target is the next observed same-road aggregate beginning within 90 seconds of the current window end. Training requires 50 pairs, leaves the last 20% of distinct target timestamps for a chronological holdout, and keeps rows from the same timestamp together to avoid splitting one city time slice between training and evaluation. It reports the model MAE/RMSE alongside a persistence baseline that carries the current aggregate forward. The metadata includes relative MAE improvement against that baseline; a positive value means the model did better on the holdout. It does not impose an accuracy threshold or claim calibrated forecasts. Prediction timestamps estimate one minute beyond the latest aggregate window, so real-data evaluation is still required before operational use.
