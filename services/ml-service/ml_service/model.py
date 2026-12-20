from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, mean_squared_error
from xgboost import XGBRegressor

from ml_service.database import aggregate_history, latest_aggregates, store_prediction
from ml_service.features import FEATURE_COLUMNS, build_features
from ml_service.settings import settings

LOG = logging.getLogger(__name__)
MODEL_FILE = settings.model_dir / "congestion-xgb.joblib"
METADATA_FILE = settings.model_dir / "metadata.json"


def _supervised_rows(frame: pd.DataFrame) -> pd.DataFrame:
    ordered = frame.sort_values(["road_id", "time_window_start"]).copy()
    grouped = ordered.groupby("road_id", sort=False)
    ordered["target_speed"] = grouped["average_speed"].shift(-1)
    ordered["target_count"] = grouped["total_vehicle_count"].shift(-1)
    ordered["target_time"] = grouped["time_window_start"].shift(-1)
    delta = pd.to_datetime(ordered["target_time"], utc=True) - pd.to_datetime(ordered["time_window_end"], utc=True)
    ordered = ordered[(ordered["target_speed"].notna()) & (delta >= pd.Timedelta(0)) & (delta <= pd.Timedelta(seconds=90))]
    return ordered


def train_model() -> dict[str, Any]:
    frame = aggregate_history()
    if frame.empty:
        raise ValueError("No traffic aggregates found. Run the Phase 2 simulator and Phase 3 streaming first.")
    frame["road_id"] = frame["road_id"].astype(str)
    supervised = _supervised_rows(frame)
    if len(supervised) < 50:
        raise ValueError(f"Need at least 50 consecutive road aggregate pairs for a 40/10 chronological train/holdout split; found {len(supervised)}. Generate more data before training.")
    vocabulary = {road_id: index for index, road_id in enumerate(sorted(frame["road_id"].unique()))}
    features = build_features(supervised, vocabulary)
    y_speed = supervised["target_speed"].astype(float).to_numpy()
    y_count = supervised["target_count"].astype(float).to_numpy()
    times = pd.to_datetime(supervised["target_time"], utc=True)
    target_times = times.astype("int64").to_numpy()
    unique_times = np.sort(np.unique(target_times))
    if len(unique_times) < 2:
        raise ValueError("Need multiple distinct target timestamps for chronological evaluation")
    split_at = max(1, min(len(unique_times) - 1, int(len(unique_times) * 0.8)))
    cutoff = unique_times[split_at]
    train_indices = np.flatnonzero(target_times < cutoff)
    test_indices = np.flatnonzero(target_times >= cutoff)
    if len(train_indices) < 40 or len(test_indices) < 10:
        raise ValueError("Need at least 40 training pairs and 10 holdout pairs after splitting by target timestamp; collect more distinct time periods.")
    speed_model = XGBRegressor(
        n_estimators=180, max_depth=4, learning_rate=0.05, subsample=0.9,
        colsample_bytree=0.9, objective="reg:squarederror", n_jobs=2, random_state=42,
    )
    count_model = XGBRegressor(
        n_estimators=180, max_depth=4, learning_rate=0.05, subsample=0.9,
        colsample_bytree=0.9, objective="reg:squarederror", n_jobs=2, random_state=43,
    )
    speed_model.fit(features.iloc[train_indices], y_speed[train_indices])
    count_model.fit(features.iloc[train_indices], y_count[train_indices])
    speed_pred = np.maximum(0, speed_model.predict(features.iloc[test_indices]))
    count_pred = np.maximum(0, count_model.predict(features.iloc[test_indices]))
    baseline_speed = supervised["average_speed"].astype(float).to_numpy()[test_indices]
    baseline_count = supervised["total_vehicle_count"].astype(float).to_numpy()[test_indices]
    speed_mae = float(mean_absolute_error(y_speed[test_indices], speed_pred))
    count_mae = float(mean_absolute_error(y_count[test_indices], count_pred))
    baseline_speed_mae = float(mean_absolute_error(y_speed[test_indices], baseline_speed))
    baseline_count_mae = float(mean_absolute_error(y_count[test_indices], baseline_count))
    version = datetime.now(timezone.utc).strftime("xgb-%Y%m%dT%H%M%SZ")
    metadata = {
        "model_version": version,
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "training_rows": int(len(train_indices)),
        "evaluation_rows": int(len(test_indices)),
        "features": FEATURE_COLUMNS,
        "road_vocabulary": vocabulary,
        "horizon": "next road aggregate beginning within 90 seconds of the current window end",
        "evaluation_method": "last 20 percent of distinct target timestamps, with equal timestamps kept together; compared with carrying forward the current aggregate",
        "metrics": {
            "speed_mae_kmh": speed_mae,
            "speed_rmse_kmh": float(np.sqrt(mean_squared_error(y_speed[test_indices], speed_pred))),
            "vehicle_count_mae": count_mae,
            "vehicle_count_rmse": float(np.sqrt(mean_squared_error(y_count[test_indices], count_pred))),
        },
        "persistence_baseline": {
            "speed_mae_kmh": baseline_speed_mae,
            "vehicle_count_mae": baseline_count_mae,
        },
        "mae_improvement_over_baseline": {
            "speed_percent": (baseline_speed_mae - speed_mae) / baseline_speed_mae * 100 if baseline_speed_mae > 0 else None,
            "vehicle_count_percent": (baseline_count_mae - count_mae) / baseline_count_mae * 100 if baseline_count_mae > 0 else None,
        },
    }
    settings.model_dir.mkdir(parents=True, exist_ok=True)
    bundle = {"speed_model": speed_model, "count_model": count_model, "metadata": metadata}
    temp_model = MODEL_FILE.with_suffix(".joblib.part")
    joblib.dump(bundle, temp_model)
    temp_model.replace(MODEL_FILE)
    temp_metadata = METADATA_FILE.with_suffix(".json.part")
    temp_metadata.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    temp_metadata.replace(METADATA_FILE)
    LOG.info("Trained %s from %d pairs; metrics=%s", version, len(supervised), metadata["metrics"])
    return metadata


def model_metadata() -> dict[str, Any] | None:
    if not METADATA_FILE.is_file():
        return None
    return json.loads(METADATA_FILE.read_text(encoding="utf-8"))


def predict(road_id: str | None = None) -> list[dict[str, Any]]:
    if not MODEL_FILE.is_file():
        raise RuntimeError("No trained model is available. Call POST /train first.")
    bundle = joblib.load(MODEL_FILE)
    metadata = bundle["metadata"]
    latest = latest_aggregates(road_id)
    if latest.empty:
        raise ValueError(f"No recent aggregates found for road {road_id or '(any)'}")
    features = build_features(latest, metadata["road_vocabulary"])
    speed = np.maximum(0, bundle["speed_model"].predict(features))
    counts = np.maximum(0, np.rint(bundle["count_model"].predict(features))).astype("int64")
    now = datetime.now(timezone.utc)
    outputs = []
    for index, (_, latest_row) in enumerate(latest.iterrows()):
        predicted_speed = float(speed[index])
        predicted_count = int(counts[index])
        level = "red" if predicted_speed < 15 else "yellow" if predicted_speed < 30 else "green"
        forecast = latest_row["time_window_end"] + timedelta(minutes=1)
        identity = f"{latest_row['road_id']}|{forecast.isoformat()}|{metadata['model_version']}"
        record = {
            "prediction_id": "PRED-" + hashlib.sha256(identity.encode()).hexdigest()[:24],
            "road_id": str(latest_row["road_id"]),
            "prediction_timestamp": now,
            "forecast_timestamp": forecast,
            "predicted_speed": round(predicted_speed, 3),
            "predicted_vehicle_count": predicted_count,
            "predicted_congestion_level": level,
            "model_version": metadata["model_version"],
        }
        store_prediction(record)
        outputs.append({**record,
                        "prediction_timestamp": now.isoformat().replace("+00:00", "Z"),
                        "forecast_timestamp": forecast.isoformat().replace("+00:00", "Z")})
    if outputs:
        from kafka import KafkaProducer

        producer = KafkaProducer(
            bootstrap_servers=settings.kafka_bootstrap_servers,
            value_serializer=lambda value: json.dumps(value, separators=(",", ":")).encode("utf-8"),
            key_serializer=lambda value: value.encode("utf-8"),
            acks="all", retries=10, max_in_flight_requests_per_connection=1,
        )
        try:
            for record in outputs:
                producer.send("traffic.predictions", key=record["road_id"], value=record)
            producer.flush(timeout=30)
        finally:
            producer.close()
    return outputs
