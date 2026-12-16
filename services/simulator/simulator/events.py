"""Canonical event formatting and append-only local outbox."""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_timestamp(value: datetime | None = None) -> str:
    stamp = value or datetime.now(timezone.utc)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def traffic_event(
    *,
    event_id: str,
    road_id: str,
    latitude: float,
    longitude: float,
    vehicle_count: int,
    average_speed: float,
    timestamp: datetime,
    source: str,
) -> dict[str, Any]:
    if not event_id or not road_id or not source:
        raise ValueError("event_id, road_id, and source are required")
    if not math.isfinite(latitude) or not math.isfinite(longitude):
        raise ValueError("event coordinates must be finite numbers")
    if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        raise ValueError("event coordinates must be valid WGS84")
    if not math.isfinite(average_speed) or vehicle_count < 0 or average_speed < 0:
        raise ValueError("vehicle_count and average_speed must be finite and nonnegative")
    return {
        "event_id": event_id,
        "road_id": road_id,
        "latitude": latitude,
        "longitude": longitude,
        "vehicle_count": vehicle_count,
        "average_speed": round(average_speed, 3),
        "timestamp": utc_timestamp(timestamp),
        "source": source,
    }


class JsonlOutbox:
    """Append canonical records for later ingestion by the streaming phase."""

    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._handle = self.path.open("a", encoding="utf-8", newline="\n")

    def write(self, record: dict[str, Any]) -> None:
        self._handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
        self._handle.flush()

    def close(self) -> None:
        self._handle.flush()
        self._handle.close()

    def __enter__(self) -> JsonlOutbox:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
