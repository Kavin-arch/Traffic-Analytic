"""Minimal, secret-safe TomTom Flow Segment Data coverage probe."""

from __future__ import annotations

import json
import logging
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from simulator.config import Settings

LOG = logging.getLogger(__name__)
ENDPOINT = "https://api.tomtom.com/traffic/services/4/flowSegmentData/absolute/10/json"


def probe_flow_segment(settings: Settings) -> None:
    """Request the nearest traffic segment at the region center, without logging the API key or URL."""
    api_key = os.getenv("TOMTOM_API_KEY", "").strip()
    if not api_key:
        raise ValueError("TOMTOM_API_KEY is not configured in the environment")

    query = urlencode({"key": api_key, "point": f"{settings.latitude},{settings.longitude}"})
    request = Request(f"{ENDPOINT}?{query}", headers={"Accept": "application/json", "User-Agent": "traffic-analytics-local-probe/1.0"})
    try:
        with urlopen(request, timeout=20) as response:
            payload = json.loads(response.read())
    except HTTPError as exc:
        # Do not print the exception or URL: both can contain the credential.
        raise RuntimeError(f"TomTom Flow Segment Data rejected the request (HTTP {exc.code}); check API access and usage limits") from None
    except (URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"TomTom Flow Segment Data request failed ({type(exc).__name__})") from None

    segment = payload.get("flowSegmentData")
    if not isinstance(segment, dict) or "currentSpeed" not in segment:
        raise RuntimeError("TomTom returned a successful response without flow segment speed data")
    coordinate_data = segment.get("coordinates", {}).get("coordinate", [])
    LOG.info(
        "TomTom Flow Segment Data is available at the configured center: current_speed=%s km/h, "
        "free_flow_speed=%s km/h, confidence=%s, road_closure=%s, shape_points=%d",
        segment.get("currentSpeed"), segment.get("freeFlowSpeed"), segment.get("confidence"),
        segment.get("roadClosure"), len(coordinate_data) if isinstance(coordinate_data, list) else 0,
    )
