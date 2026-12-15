"""Download/cache a bounded OSM extract, convert it with netconvert, and load road metadata."""

from __future__ import annotations

import logging
import os
import re
import subprocess
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from simulator.config import Settings
from simulator.storage import database, upsert_roads

LOG = logging.getLogger(__name__)

ROAD_HIGHWAYS = {
    "motorway", "motorway_link", "trunk", "trunk_link", "primary", "primary_link",
    "secondary", "secondary_link", "tertiary", "tertiary_link", "unclassified",
    "residential", "living_street", "service", "road",
}
USER_AGENT = "traffic-analytics-simulator/0.1 (OSM import; contact repository owner)"


def overpass_query(bbox: tuple[float, float, float, float]) -> str:
    south, west, north, east = bbox
    return (
        "[out:xml][timeout:60];"
        f'way["highway"]({south},{west},{north},{east});'
        "(._;>;);out body;"
    )


def download_osm(settings: Settings, output_path: Path, *, force: bool = False) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cache_seconds = max(0, settings.osm_cache_hours) * 3600
    if not force and output_path.exists() and time.time() - output_path.stat().st_mtime < cache_seconds:
        LOG.info("Using cached OSM extract %s", output_path)
        return output_path

    body = urlencode({"data": overpass_query(settings.bbox)}).encode("utf-8")
    request = Request(
        settings.overpass_url,
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": USER_AGENT},
        method="POST",
    )
    temporary = output_path.with_suffix(output_path.suffix + ".part")
    for attempt in range(4):
        try:
            with urlopen(request, timeout=settings.request_timeout_seconds) as response:
                content_type = response.headers.get("Content-Type", "")
                payload = response.read(64 * 1024 * 1024 + 1)
            if len(payload) > 64 * 1024 * 1024:
                raise ValueError("Overpass extract exceeds the 64 MiB safety limit")
            if not payload.lstrip().startswith(b"<?xml") and b"<osm" not in payload[:1000]:
                raise ValueError(f"Overpass returned an unexpected response ({content_type})")
            temporary.write_bytes(payload)
            temporary.replace(output_path)
            return output_path
        except HTTPError as exc:
            if attempt == 3 or exc.code not in {429, 502, 503, 504}:
                raise RuntimeError(f"Overpass request failed with HTTP {exc.code}") from exc
            retry_after = exc.headers.get("Retry-After")
            delay = min(60, int(retry_after)) if retry_after and retry_after.isdigit() else 2 ** attempt * 2
            LOG.warning("Overpass returned HTTP %s; retrying in %ss", exc.code, delay)
            time.sleep(delay)
        except (URLError, TimeoutError) as exc:
            if attempt == 3:
                raise RuntimeError(f"Unable to fetch OSM extract: {exc}") from exc
            delay = 2 ** attempt * 2
            LOG.warning("OSM request failed; retrying in %ss", delay)
            time.sleep(delay)
        finally:
            if temporary.exists():
                temporary.unlink()
    raise RuntimeError("OSM download failed after retries")


def _parse_maxspeed(value: str | None) -> float | None:
    if not value:
        return None
    match = re.search(r"(\d+(?:\.\d+)?)\s*(mph|km/?h)?", value, re.IGNORECASE)
    if not match:
        return None
    speed = float(match.group(1))
    if match.group(2) and match.group(2).lower() == "mph":
        speed *= 1.609344
    return speed if speed > 0 else None


def _way_source_ids(net_file: Path) -> set[str]:
    source_ids: set[str] = set()
    for _, element in ET.iterparse(net_file, events=("end",)):
        if element.tag != "edge" or element.get("id", "").startswith(":"):
            element.clear()
            continue
        original_ids = [
            param.get("value", "")
            for param in element.iter("param")
            if param.get("key") == "origId"
        ]
        edge_id = element.get("id", "")
        if not original_ids:
            original_ids = [edge_id.lstrip("-").split("#", 1)[0]]
        for original_id in original_ids:
            for part in re.split(r"[,; ]+", original_id.strip()):
                if part.isdigit():
                    source_ids.add(part)
        element.clear()
    return source_ids


def parse_road_ways(osm_file: Path, settings: Settings, source_ids: set[str] | None = None) -> list[dict[str, Any]]:
    nodes: dict[str, tuple[float, float]] = {}
    roads: list[dict[str, Any]] = []
    for _, element in ET.iterparse(osm_file, events=("end",)):
        if element.tag == "node":
            node_id, lat, lon = element.get("id"), element.get("lat"), element.get("lon")
            if node_id and lat and lon:
                nodes[node_id] = (float(lat), float(lon))
            element.clear()
            continue
        if element.tag != "way":
            continue
        way_id = element.get("id")
        tags = {tag.get("k", ""): tag.get("v", "") for tag in element.findall("tag")}
        highway = tags.get("highway", "")
        if not way_id or highway not in ROAD_HIGHWAYS or (source_ids is not None and way_id not in source_ids):
            element.clear()
            continue
        points = [nodes[ref.get("ref", "")] for ref in element.findall("nd") if ref.get("ref") in nodes]
        element.clear()
        if len(points) < 2:
            continue
        geometry = {"type": "LineString", "coordinates": [[lon, lat] for lat, lon in points]}
        roads.append({
            "road_id": f"osm-way-{way_id}",
            "road_name": tags.get("name") or f"Unnamed {highway} road {way_id}",
            "road_type": highway,
            "start_latitude": points[0][0],
            "start_longitude": points[0][1],
            "end_latitude": points[-1][0],
            "end_longitude": points[-1][1],
            "city": settings.city,
            "geometry": geometry,
            "free_flow_speed": _parse_maxspeed(tags.get("maxspeed")),
        })
    return roads


def convert_osm_to_sumo(osm_file: Path, net_file: Path, timeout: int = 300) -> None:
    executable = os.getenv("NETCONVERT_BINARY", "netconvert")
    net_file.parent.mkdir(parents=True, exist_ok=True)
    command = [
        executable,
        "--osm-files", str(osm_file),
        "--output.original-names",
        "--output.street-names",
        "--keep-edges.by-vclass", "passenger",
        "--no-turnarounds",
        "-o", str(net_file),
    ]
    LOG.info("Converting OSM extract to SUMO network")
    try:
        subprocess.run(command, check=True, timeout=timeout, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise RuntimeError("netconvert is unavailable; run this command in the SUMO simulator image") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "").strip()[-3000:]
        raise RuntimeError(f"netconvert failed: {detail}") from exc


def import_region(settings: Settings, *, source_file: Path | None = None, force_download: bool = False) -> tuple[Path, int]:
    osm_file = source_file or settings.data_dir / "osm" / f"{settings.region_name.lower().replace(' ', '-')}.osm.xml"
    if source_file is None:
        download_osm(settings, osm_file, force=force_download)
    if not osm_file.is_file():
        raise FileNotFoundError(f"OSM source file does not exist: {osm_file}")
    convert_osm_to_sumo(osm_file, settings.net_file)
    source_ids = _way_source_ids(settings.net_file)
    roads = parse_road_ways(osm_file, settings, source_ids=source_ids)
    if not roads:
        raise RuntimeError("No passenger-road geometries were found in the converted OSM extract")
    with database(settings) as connection:
        if connection is None:
            LOG.warning("DB_HOST is unset; roads were not written to PostgreSQL")
        else:
            upsert_roads(connection, roads)
    return settings.net_file, len(roads)
