"""Run SUMO through TraCI and emit road-level GPS traffic observations."""

from __future__ import annotations

import logging
import os
import random
import re
import sys
import time
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from simulator.config import Settings
from simulator.events import JsonlOutbox, traffic_event
from simulator.osm_importer import _way_source_ids

LOG = logging.getLogger(__name__)


def _sumo_modules() -> tuple[Any, Any]:
    sumo_home = os.getenv("SUMO_HOME", "/usr/share/sumo")
    tools_path = str(Path(sumo_home) / "tools")
    if tools_path not in sys.path:
        sys.path.append(tools_path)
    try:
        import sumolib
        import traci
    except ImportError as exc:
        raise RuntimeError("SUMO tools are unavailable; use the SUMO simulator container") from exc
    return sumolib, traci


def _edge_to_road_id(net_file: Path) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for _, edge in ET.iterparse(net_file, events=("end",)):
        if edge.tag != "edge":
            continue
        edge_id = edge.get("id", "")
        if not edge_id or edge_id.startswith(":"):
            edge.clear()
            continue
        originals = [
            param.get("value", "")
            for param in edge.iter("param")
            if param.get("key") == "origId"
        ]
        if not originals:
            originals = [edge_id.lstrip("-").split("#", 1)[0]]
        for original in originals:
            match = re.search(r"\d+", original)
            if match:
                mapping[edge_id] = f"osm-way-{match.group(0)}"
                break
        edge.clear()
    return mapping


def _write_sumo_inputs(settings: Settings, net_file: Path, duration: int, count: int) -> tuple[Path, Path]:
    sumolib, _ = _sumo_modules()
    net = sumolib.net.readNet(str(net_file))
    edges = [edge for edge in net.getEdges(withInternal=False) if not edge.isSpecial() and edge.getLength() > 5]
    if len(edges) < 2:
        raise RuntimeError("The SUMO network needs at least two passenger-road edges")
    rng = random.Random(settings.random_seed)
    routes_dir = settings.data_dir / "sumo"
    routes_dir.mkdir(parents=True, exist_ok=True)
    route_path = routes_dir / "demand.rou.xml"
    config_path = routes_dir / "simulation.sumocfg"
    routes = ET.Element("routes")
    ET.SubElement(routes, "vType", {
        "id": "passenger", "vClass": "passenger", "length": "4.5", "maxSpeed": "55.0",
        "accel": "2.6", "decel": "4.5", "sigma": "0.5",
    })
    added = 0
    attempts = max(100, count * 40)
    for attempt in range(attempts):
        if added >= count:
            break
        origin, destination = rng.sample(edges, 2)
        try:
            route, _ = net.getShortestPath(origin, destination, vClass="passenger")
        except (RuntimeError, ValueError):
            continue
        if not route or len(route) < 2:
            continue
        route_id = f"route-{added:06d}"
        ET.SubElement(routes, "route", {"id": route_id, "edges": " ".join(edge.getID() for edge in route)})
        depart = rng.uniform(0, max(0, duration - 1))
        ET.SubElement(routes, "vehicle", {
            "id": f"vehicle-{added:06d}", "type": "passenger", "route": route_id,
            "depart": f"{depart:.2f}", "departLane": "best", "departSpeed": "max",
        })
        added += 1
    if added == 0:
        raise RuntimeError("SUMO could not generate any routes; check OSM network connectivity")
    if added < count:
        LOG.warning("Generated %d of %d requested routes because the network has limited connectivity", added, count)
    ET.ElementTree(routes).write(route_path, encoding="utf-8", xml_declaration=True)
    configuration = ET.Element("configuration")
    inputs = ET.SubElement(configuration, "input")
    ET.SubElement(inputs, "net-file", {"value": str(net_file.resolve())})
    ET.SubElement(inputs, "route-files", {"value": str(route_path.resolve())})
    time_config = ET.SubElement(configuration, "time")
    ET.SubElement(time_config, "begin", {"value": "0"})
    ET.SubElement(time_config, "end", {"value": str(duration)})
    ET.SubElement(time_config, "step-length", {"value": str(settings.simulation_step_seconds)})
    ET.ElementTree(configuration).write(config_path, encoding="utf-8", xml_declaration=True)
    return config_path, route_path


def run_simulation(settings: Settings, net_file: Path | None = None, *, realtime: bool = False, stop_requested=None) -> int:
    net_file = net_file or settings.net_file
    if not net_file.is_file():
        raise FileNotFoundError(f"SUMO network not found at {net_file}; run 'osm-import' first")
    if settings.simulation_duration_seconds <= 0 or settings.vehicle_count <= 0:
        raise ValueError("simulation duration and vehicle count must be positive")
    sumolib, traci = _sumo_modules()
    config_file, _ = _write_sumo_inputs(
        settings, net_file, settings.simulation_duration_seconds, settings.vehicle_count
    )
    road_by_edge = _edge_to_road_id(net_file)
    binary = os.getenv("SUMO_BINARY", "sumo")
    started_at = datetime.now(timezone.utc)
    monotonic_start = time.monotonic()
    output_count = 0
    step_length = settings.simulation_step_seconds
    sample_every = max(1, settings.sample_interval_seconds)
    next_sample = sample_every
    LOG.info("Starting SUMO with %d route vehicles from %s", settings.vehicle_count, net_file)
    traci.start([
        binary, "-c", str(config_file), "--no-step-log", "true", "--duration-log.disable", "true",
    ])
    try:
        with JsonlOutbox(settings.event_output) as outbox:
            while traci.simulation.getMinExpectedNumber() > 0 and not (stop_requested and stop_requested()):
                traci.simulationStep()
                simulation_time = float(traci.simulation.getTime())
                if realtime:
                    remaining = monotonic_start + simulation_time - time.monotonic()
                    if remaining > 0:
                        time.sleep(remaining)
                if simulation_time + 1e-6 < next_sample:
                    continue
                groups: dict[str, list[tuple[float, float, float]]] = defaultdict(list)
                for vehicle_id in traci.vehicle.getIDList():
                    edge_id = traci.vehicle.getRoadID(vehicle_id)
                    road_id = road_by_edge.get(edge_id)
                    if not road_id:
                        continue
                    x, y = traci.vehicle.getPosition(vehicle_id)
                    lon, lat = traci.simulation.convertGeo(x, y)
                    speed_kmh = float(traci.vehicle.getSpeed(vehicle_id)) * 3.6
                    groups[road_id].append((float(lat), float(lon), speed_kmh))
                stamp = datetime.now(timezone.utc) if realtime else started_at + timedelta(seconds=simulation_time)
                for road_id, vehicles in groups.items():
                    event_id = str(uuid5(NAMESPACE_URL, f"{road_id}|{stamp.isoformat()}"))
                    count = len(vehicles)
                    event = traffic_event(
                        event_id=event_id,
                        road_id=road_id,
                        latitude=sum(item[0] for item in vehicles) / count,
                        longitude=sum(item[1] for item in vehicles) / count,
                        vehicle_count=count,
                        average_speed=sum(item[2] for item in vehicles) / count,
                        timestamp=stamp,
                        source="sumo",
                    )
                    outbox.write(event)
                    output_count += 1
                next_sample += sample_every
    finally:
        traci.close()
    LOG.info("SUMO run finished; wrote %d road samples to %s", output_count, settings.event_output)
    return output_count
