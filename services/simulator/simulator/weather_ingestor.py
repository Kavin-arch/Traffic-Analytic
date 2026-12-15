"""Open-Meteo current and historical weather ingestion with an explicit mock fallback."""

from __future__ import annotations

import hashlib
import json
import logging
import random
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from simulator.config import Settings
from simulator.storage import database, upsert_weather

LOG = logging.getLogger(__name__)
USER_AGENT = "traffic-analytics-simulator/0.1 (weather ingestion; Open-Meteo)"
CURRENT_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"


def _fetch(url: str, parameters: dict[str, str], timeout: int) -> dict[str, Any]:
    request_url = f"{url}?{urlencode(parameters)}"
    request = Request(request_url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urlopen(request, timeout=timeout) as response:
        result = json.load(response)
    if not isinstance(result, dict):
        raise ValueError("Weather provider returned a non-object response")
    return result


def _weather_description(code: Any) -> str:
    try:
        value = int(code)
    except (TypeError, ValueError):
        return "unknown"
    if value == 0:
        return "clear"
    if value in {1, 2, 3}:
        return "cloudy"
    if value in {45, 48}:
        return "fog"
    if value in {51, 53, 55, 56, 57}:
        return "drizzle"
    if value in {61, 63, 65, 66, 67, 80, 81, 82}:
        return "rain"
    if value in {71, 73, 75, 77, 85, 86}:
        return "snow"
    if value in {95, 96, 99}:
        return "thunderstorm"
    return "unknown"


def _as_utc(value: str) -> datetime:
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc)


def _weather_row(location: str, stamp: datetime, temperature: Any, humidity: Any, rain: Any, code: Any, source: str) -> dict[str, Any]:
    timestamp = stamp.astimezone(timezone.utc).replace(microsecond=0)
    key = f"{location}|{timestamp.isoformat()}|{source}"
    weather_id = "WX-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
    return {
        "weather_id": weather_id,
        "location": location,
        "timestamp": timestamp,
        "temperature": float(temperature) if temperature is not None else None,
        "humidity": float(humidity) if humidity is not None else None,
        "rainfall": max(0.0, float(rain)) if rain is not None else None,
        "weather_condition": _weather_description(code),
        "source": source,
    }


def _mock_rows(settings: Settings, stamps: list[datetime]) -> list[dict[str, Any]]:
    rows = []
    for stamp in stamps:
        seed = int(hashlib.sha256(f"{settings.latitude}:{settings.longitude}:{stamp.isoformat()}".encode()).hexdigest()[:16], 16)
        rng = random.Random(seed)
        rain = round(rng.uniform(0.0, 4.0), 1) if rng.random() < 0.2 else 0.0
        code = 61 if rain else (2 if rng.random() < 0.35 else 0)
        rows.append(_weather_row(
            settings.region_name,
            stamp,
            round(27 + rng.uniform(-4.0, 4.0), 1),
            round(rng.uniform(35.0, 92.0), 1),
            rain,
            code,
            "mock",
        ))
    return rows


def current_weather(settings: Settings, *, fallback: str = "mock") -> list[dict[str, Any]]:
    parameters = {
        "latitude": str(settings.latitude),
        "longitude": str(settings.longitude),
        "current": "temperature_2m,relative_humidity_2m,precipitation,weather_code",
        "timezone": "UTC",
    }
    try:
        response = _fetch(CURRENT_URL, parameters, settings.request_timeout_seconds)
        current = response.get("current")
        if not isinstance(current, dict) or not current.get("time"):
            raise ValueError("Weather response did not include current observations")
        return [_weather_row(
            settings.region_name,
            _as_utc(str(current["time"])),
            current.get("temperature_2m"),
            current.get("relative_humidity_2m"),
            current.get("precipitation"),
            current.get("weather_code"),
            "open-meteo-current",
        )]
    except Exception:
        if fallback != "mock":
            raise
        LOG.exception("Current weather lookup failed; using explicitly marked mock fallback")
        return _mock_rows(settings, [datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)])


def historical_weather(
    settings: Settings,
    start: date,
    end: date,
    *,
    fallback: str = "mock",
) -> list[dict[str, Any]]:
    if end < start:
        raise ValueError("end date must be on or after start date")
    parameters = {
        "latitude": str(settings.latitude),
        "longitude": str(settings.longitude),
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "hourly": "temperature_2m,relative_humidity_2m,precipitation,weather_code",
        "timezone": "UTC",
    }
    try:
        response = _fetch(ARCHIVE_URL, parameters, settings.request_timeout_seconds)
        hourly = response.get("hourly")
        if not isinstance(hourly, dict) or not isinstance(hourly.get("time"), list):
            raise ValueError("Historical weather response did not include hourly rows")
        times = hourly["time"]
        arrays = [hourly.get(name, []) for name in (
            "temperature_2m", "relative_humidity_2m", "precipitation", "weather_code"
        )]
        rows = []
        for index, value in enumerate(times):
            if any(index >= len(values) for values in arrays):
                continue
            rows.append(_weather_row(
                settings.region_name,
                _as_utc(str(value)),
                arrays[0][index], arrays[1][index], arrays[2][index], arrays[3][index],
                "open-meteo-archive",
            ))
        if rows:
            return rows
        raise ValueError("Historical weather response contained no complete hourly rows")
    except Exception:
        if fallback != "mock":
            raise
        LOG.exception("Historical weather lookup failed; using explicitly marked mock fallback")
        first = datetime.combine(start, datetime.min.time(), tzinfo=timezone.utc)
        last = datetime.combine(end + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)
        stamps: list[datetime] = []
        cursor = first
        while cursor < last:
            stamps.append(cursor)
            cursor += timedelta(hours=1)
        return _mock_rows(settings, stamps)


def store_weather(settings: Settings, rows: list[dict[str, Any]]) -> int:
    if not rows:
        return 0
    with database(settings) as connection:
        if connection is not None:
            return upsert_weather(connection, rows)
    output = settings.weather_output
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("a", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            serializable = dict(row)
            serializable["timestamp"] = row["timestamp"].isoformat().replace("+00:00", "Z")
            handle.write(json.dumps(serializable, separators=(",", ":")) + "\n")
    return len(rows)
