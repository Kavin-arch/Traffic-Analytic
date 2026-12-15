from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from ml_service.model import model_metadata, predict, train_model

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield


app = FastAPI(title="Traffic Congestion ML Service", version="0.1.0", lifespan=lifespan)


class PredictionResponse(BaseModel):
    prediction_id: str
    road_id: str
    prediction_timestamp: str
    forecast_timestamp: str
    predicted_speed: float = Field(ge=0)
    predicted_vehicle_count: int = Field(ge=0)
    predicted_congestion_level: str
    model_version: str


@app.get("/health")
def health() -> dict[str, Any]:
    metadata = model_metadata()
    return {"status": "ok", "model_loaded": metadata is not None,
            "model_version": metadata.get("model_version") if metadata else None}


@app.get("/model")
def model_status() -> dict[str, Any]:
    metadata = model_metadata()
    if metadata is None:
        raise HTTPException(status_code=404, detail="No model has been trained")
    return metadata


@app.post("/train")
def train() -> dict[str, Any]:
    try:
        return train_model()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logging.exception("Model training failed")
        raise HTTPException(status_code=500, detail="Model training failed") from exc


@app.post("/predict", response_model=list[PredictionResponse])
def predict_latest(road_id: str | None = None) -> list[dict[str, Any]]:
    try:
        return predict(road_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        logging.exception("Prediction failed")
        raise HTTPException(status_code=500, detail="Prediction failed") from exc
