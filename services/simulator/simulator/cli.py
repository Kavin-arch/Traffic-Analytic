"""Command-line interface for OSM setup, SUMO, weather, and historical ingestion."""

from __future__ import annotations

import argparse
import logging
import signal
import threading
from datetime import date
from pathlib import Path
from typing import Sequence

from simulator.config import load_settings


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="traffic-simulator", description="Traffic data simulation and ingestion")
    parser.add_argument("--log-level", default="INFO", choices=("DEBUG", "INFO", "WARNING", "ERROR"))
    commands = parser.add_subparsers(dest="command", required=True)

    osm = commands.add_parser("osm-import", help="download/cache OSM, build a SUMO net, and sync road segments")
    osm.add_argument("--source", type=Path, help="use an existing .osm/.osm.xml extract instead of Overpass")
    osm.add_argument("--refresh", action="store_true", help="refresh the cached Overpass extract")

    simulate = commands.add_parser("simulate", help="run SUMO and write road-level GPS samples to the outbox")
    simulate.add_argument("--net", type=Path, help="SUMO net.xml; defaults to SUMO_NET_FILE")
    simulate.add_argument("--vehicles", type=int, help="number of simulated vehicles")
    simulate.add_argument("--duration", type=int, help="simulation duration in seconds")

    live = commands.add_parser("simulate-live", help="continuously emit wall-clock-paced SUMO demo events")
    live.add_argument("--net", type=Path, help="SUMO net.xml; defaults to SUMO_NET_FILE")
    live.add_argument("--retry-delay", type=int, default=5, help="seconds between completed or failed SUMO sessions")

    commands.add_parser("tomtom-probe", help="make one TomTom Flow Segment Data request at the configured region center")

    current = commands.add_parser("weather-current", help="ingest current weather or an explicitly marked mock fallback")
    current.add_argument("--fallback", choices=("mock", "error"), default="mock")

    history_weather = commands.add_parser("weather-history", help="ingest hourly weather archive data")
    history_weather.add_argument("--start", type=date.fromisoformat, required=True)
    history_weather.add_argument("--end", type=date.fromisoformat, required=True)
    history_weather.add_argument("--fallback", choices=("mock", "error"), default="mock")

    history = commands.add_parser("load-history", help="normalize historical traffic CSV or Parquet into the raw-event outbox")
    history.add_argument("input", type=Path)
    history.add_argument("--speed-unit", choices=("kmh", "mph"), default="kmh")
    for column in ("event-id", "road-id", "latitude", "longitude", "vehicle-count", "average-speed", "timestamp"):
        history.add_argument(f"--{column}-column", help=f"source column name for {column}")
    history.add_argument("--quarantine", type=Path)

    archive = commands.add_parser("archive-history", help="export TimescaleDB history to partitioned Parquet objects in S3/MinIO")
    archive.add_argument("--start", type=date.fromisoformat, required=True, help="first UTC calendar day to archive")
    archive.add_argument("--end", type=date.fromisoformat, required=True, help="last UTC calendar day to archive")
    archive.add_argument("--table", choices=("all", "traffic_events", "traffic_aggregates"), default="all")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(level=getattr(logging, args.log_level), format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = load_settings()
    try:
        if args.command == "osm-import":
            from simulator.osm_importer import import_region

            net_file, road_count = import_region(settings, source_file=args.source, force_download=args.refresh)
            logging.info("Imported %d road segments; SUMO network: %s", road_count, net_file)
            return 0
        if args.command == "simulate":
            from dataclasses import replace
            from simulator.sumo_runner import run_simulation

            selected = replace(
                settings,
                vehicle_count=args.vehicles if args.vehicles is not None else settings.vehicle_count,
                simulation_duration_seconds=args.duration if args.duration is not None else settings.simulation_duration_seconds,
            )
            run_simulation(selected, args.net)
            return 0
        if args.command == "simulate-live":
            from simulator.live import run_live

            stop = threading.Event()
            previous_handlers = {}
            for signum in (signal.SIGINT, signal.SIGTERM):
                previous_handlers[signum] = signal.signal(signum, lambda *_: stop.set())
            try:
                run_live(settings, stop, args.net, args.retry_delay)
            finally:
                for signum, handler in previous_handlers.items():
                    signal.signal(signum, handler)
            return 0
        if args.command == "tomtom-probe":
            from simulator.tomtom import probe_flow_segment

            probe_flow_segment(settings)
            return 0
        if args.command == "weather-current":
            from simulator.weather_ingestor import current_weather, store_weather

            count = store_weather(settings, current_weather(settings, fallback=args.fallback))
            logging.info("Stored %d current weather row(s)", count)
            return 0
        if args.command == "weather-history":
            from simulator.weather_ingestor import historical_weather, store_weather

            rows = historical_weather(settings, args.start, args.end, fallback=args.fallback)
            count = store_weather(settings, rows)
            logging.info("Stored %d historical weather row(s)", count)
            return 0
        if args.command == "load-history":
            from simulator.historical_loader import load_history

            columns = {
                "event_id": args.event_id_column,
                "road_id": args.road_id_column,
                "latitude": args.latitude_column,
                "longitude": args.longitude_column,
                "vehicle_count": args.vehicle_count_column,
                "average_speed": args.average_speed_column,
                "timestamp": args.timestamp_column,
            }
            accepted, rejected = load_history(
                settings, args.input, speed_unit=args.speed_unit, columns=columns, quarantine_path=args.quarantine
            )
            logging.info("Historical load complete: accepted=%d rejected=%d", accepted, rejected)
            return 0
        if args.command == "archive-history":
            from simulator.archive import archive_history

            rows, objects = archive_history(settings, args.start, args.end, args.table)
            logging.info("History archive complete: rows=%d parquet_objects=%d", rows, objects)
            return 0
    except (OSError, RuntimeError, ValueError) as exc:
        logging.error("%s", exc)
        return 2
    parser.error(f"unknown command {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
