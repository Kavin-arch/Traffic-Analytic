"""Environment-backed settings shared by simulator commands."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    region_name: str
    city: str
    latitude: float
    longitude: float
    bbox: tuple[float, float, float, float]
    data_dir: Path
    overpass_url: str
    request_timeout_seconds: int
    osm_cache_hours: int
    db_host: str
    db_port: int
    db_name: str
    db_user: str
    db_password: str
    event_output: Path
    weather_output: Path
    net_file: Path
    simulation_duration_seconds: int
    simulation_step_seconds: float
    sample_interval_seconds: int
    vehicle_count: int
    random_seed: int

    @property
    def database_enabled(self) -> bool:
        return bool(self.db_host and self.db_name and self.db_user)


def _bbox(value: str) -> tuple[float, float, float, float]:
    try:
        parts = tuple(float(part.strip()) for part in value.split(","))
    except ValueError as exc:
        raise ValueError("OSM_BBOX must contain south,west,north,east decimal degrees") from exc
    if len(parts) != 4:
        raise ValueError("OSM_BBOX must contain south,west,north,east decimal degrees")
    south, west, north, east = parts
    if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
        raise ValueError("OSM_BBOX coordinates are outside valid WGS84 bounds")
    if north - south > 0.25 or east - west > 0.25:
        raise ValueError("OSM_BBOX is too large for the public Overpass importer; use a regional extract")
    return south, west, north, east


def load_settings() -> Settings:
    data_dir = Path(os.getenv("SIMULATOR_DATA_DIR", "./data/simulator")).expanduser()
    output_dir = Path(os.getenv("SIMULATOR_OUTPUT_DIR", str(data_dir / "outbox"))).expanduser()
    net_file = Path(os.getenv("SUMO_NET_FILE", str(data_dir / "osm" / "region.net.xml"))).expanduser()
    return Settings(
        region_name=os.getenv("REGION_NAME", "Salem"),
        city=os.getenv("REGION_CITY", "Salem, Tamil Nadu"),
        latitude=float(os.getenv("REGION_LATITUDE", "11.6643")),
        longitude=float(os.getenv("REGION_LONGITUDE", "78.1460")),
        bbox=_bbox(os.getenv("OSM_BBOX", "11.6443,78.1260,11.6843,78.1660")),
        data_dir=data_dir,
        overpass_url=os.getenv("OVERPASS_URL", "https://overpass-api.de/api/interpreter"),
        request_timeout_seconds=int(os.getenv("SOURCE_TIMEOUT_SECONDS", "90")),
        osm_cache_hours=int(os.getenv("OSM_CACHE_HOURS", "168")),
        db_host=os.getenv("DB_HOST", ""),
        db_port=int(os.getenv("DB_PORT", "5432")),
        db_name=os.getenv("POSTGRES_DB", "traffic"),
        db_user=os.getenv("POSTGRES_USER", "traffic"),
        db_password=os.getenv("POSTGRES_PASSWORD", ""),
        event_output=Path(os.getenv("EVENT_OUTPUT", str(output_dir / "traffic.raw.jsonl"))).expanduser(),
        weather_output=Path(os.getenv("WEATHER_OUTPUT", str(output_dir / "weather.jsonl"))).expanduser(),
        net_file=net_file,
        simulation_duration_seconds=int(os.getenv("SIMULATION_DURATION_SECONDS", "900")),
        simulation_step_seconds=float(os.getenv("SIMULATION_STEP_SECONDS", "1")),
        sample_interval_seconds=int(os.getenv("SAMPLE_INTERVAL_SECONDS", "5")),
        vehicle_count=int(os.getenv("SIMULATION_VEHICLE_COUNT", "300")),
        random_seed=int(os.getenv("SIMULATION_RANDOM_SEED", "20261215")),
    )
