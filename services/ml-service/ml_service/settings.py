from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    database_host: str = os.getenv("POSTGRES_HOST", "postgres")
    database_port: int = int(os.getenv("POSTGRES_PORT", "5432"))
    database_name: str = os.getenv("POSTGRES_DB", "traffic")
    database_user: str = os.getenv("POSTGRES_USER", "traffic")
    database_password: str = os.getenv("POSTGRES_PASSWORD", "traffic_dev_only")
    model_dir: Path = Path(os.getenv("MODEL_DIR", "/models"))
    kafka_bootstrap_servers: str = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092")


settings = Settings()
