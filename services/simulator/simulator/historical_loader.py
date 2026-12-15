"""Normalize CSV or Parquet traffic observations into the canonical raw-event outbox."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from simulator.config import Settings
from simulator.events import JsonlOutbox, traffic_event

LOG = logging.getLogger(__name__)
ALIASES = {
    "event_id": ("event_id", "id"),
    "road_id": ("road_id", "segment_id", "road"),
    "latitude": ("latitude", "lat"),
    "longitude": ("longitude", "lon", "lng"),
    "vehicle_count": ("vehicle_count", "vehicles", "count"),
    "average_speed": ("average_speed", "avg_speed", "speed", "speed_kmh"),
    "timestamp": ("timestamp", "time", "datetime", "event_time"),
}


def _parse_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        result = value
    elif hasattr(value, "to_pydatetime"):
        result = value.to_pydatetime()
    else:
        text = str(value).strip()
        if not text:
            raise ValueError("missing timestamp")
        result = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if result.tzinfo is None:
        result = result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


def _find_value(row: dict[str, Any], field: str, override: str | None) -> Any:
    names = (override,) if override else ALIASES[field]
    lower = {str(key).strip().lower(): value for key, value in row.items()}
    for name in names:
        if name and name.lower() in lower:
            return lower[name.lower()]
    if field == "event_id":
        return None
    raise ValueError(f"missing required column for {field}; accepted names: {', '.join(ALIASES[field])}")


def _rows(path: Path) -> Iterable[dict[str, Any]]:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        import csv

        with path.open("r", newline="", encoding="utf-8-sig") as handle:
            yield from csv.DictReader(handle)
        return
    if suffix in {".parquet", ".pq"}:
        try:
            import pandas as pd
        except ImportError as exc:
            raise RuntimeError("Parquet input requires pandas and pyarrow") from exc
        frame = pd.read_parquet(path)
        for row in frame.to_dict(orient="records"):
            yield row
        return
    raise ValueError("historical traffic input must be CSV or Parquet")


def normalize_row(
    row: dict[str, Any],
    index: int,
    source_name: str,
    speed_unit: str,
    columns: dict[str, str | None],
) -> dict[str, Any]:
    stamp = _parse_datetime(_find_value(row, "timestamp", columns.get("timestamp")))
    road_id = str(_find_value(row, "road_id", columns.get("road_id"))).strip()
    lat = float(_find_value(row, "latitude", columns.get("latitude")))
    lon = float(_find_value(row, "longitude", columns.get("longitude")))
    count = int(float(_find_value(row, "vehicle_count", columns.get("vehicle_count"))))
    speed = float(_find_value(row, "average_speed", columns.get("average_speed")))
    if speed_unit == "mph":
        speed *= 1.609344
    raw_id = _find_value(row, "event_id", columns.get("event_id"))
    if raw_id is None or not str(raw_id).strip():
        identity = f"{source_name}|{index}|{road_id}|{stamp.isoformat()}"
        raw_id = "HIST-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
    return traffic_event(
        event_id=str(raw_id),
        road_id=road_id,
        latitude=lat,
        longitude=lon,
        vehicle_count=count,
        average_speed=speed,
        timestamp=stamp,
        source=f"historical:{source_name}",
    )


def load_history(
    settings: Settings,
    input_path: Path,
    *,
    speed_unit: str = "kmh",
    columns: dict[str, str | None] | None = None,
    quarantine_path: Path | None = None,
) -> tuple[int, int]:
    if not input_path.is_file():
        raise FileNotFoundError(input_path)
    if speed_unit not in {"kmh", "mph"}:
        raise ValueError("speed_unit must be kmh or mph")
    selected_columns = columns or {}
    quarantine_path = quarantine_path or settings.event_output.with_name("historical-quarantine.jsonl")
    quarantine_path.parent.mkdir(parents=True, exist_ok=True)
    accepted = rejected = 0
    with JsonlOutbox(settings.event_output) as outbox, quarantine_path.open("a", encoding="utf-8") as quarantine:
        for index, row in enumerate(_rows(input_path), start=1):
            try:
                event = normalize_row(row, index, input_path.name, speed_unit, selected_columns)
                outbox.write(event)
                accepted += 1
            except (TypeError, ValueError, OverflowError) as exc:
                quarantine.write(json.dumps({"row_number": index, "source_file": input_path.name, "reason": str(exc), "row": row}, default=str) + "\n")
                rejected += 1
    LOG.info("Loaded %d historical events; quarantined %d invalid rows", accepted, rejected)
    return accepted, rejected
