"""Run paced SUMO sessions continuously for a live demonstration stream."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

from simulator.config import Settings
from simulator.sumo_runner import run_simulation

LOG = logging.getLogger(__name__)


def run_live(settings: Settings, stop: threading.Event, net_file: Path | None = None, retry_delay: int = 5) -> None:
    network = net_file or settings.net_file
    if retry_delay < 1:
        raise ValueError("retry delay must be at least one second")
    LOG.info("Continuous SUMO demo stream enabled; source=simulator, network=%s", network)
    while not stop.is_set():
        if not network.is_file():
            LOG.warning("Waiting for SUMO network at %s; run the OSM import first", network)
            stop.wait(retry_delay)
            continue
        try:
            count = run_simulation(settings, network, realtime=True, stop_requested=stop.is_set)
            if stop.is_set():
                break
            LOG.info("SUMO demo session ended; emitted %d samples; restarting in %ds", count, retry_delay)
        except (OSError, RuntimeError, ValueError) as exc:
            LOG.error("SUMO demo session failed: %s; retrying in %ds", exc, retry_delay)
        stop.wait(retry_delay)
    LOG.info("Continuous SUMO demo stream stopped")
