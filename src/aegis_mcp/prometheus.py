"""
Prometheus and Grafana API client for the Aegis cluster.

Communicates with Prometheus (10.1.70.25:9090) to retrieve firing
alert rules and general metrics health.
"""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_PROM_HOST = os.getenv("PROMETHEUS_HOST", "10.1.70.25")
_PROM_PORT = int(os.getenv("PROMETHEUS_PORT", "9090"))
_GRAFANA_HOST = os.getenv("GRAFANA_HOST", "10.1.70.25")
_GRAFANA_PORT = int(os.getenv("GRAFANA_PORT", "3000"))
_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "30"))

_PROM_BASE = f"http://{_PROM_HOST}:{_PROM_PORT}"
_PROM_USER = os.getenv("PROMETHEUS_USER", "")
_PROM_PASS = os.getenv("PROMETHEUS_PASSWORD", "")


def _prom_get(path: str, params: dict | None = None) -> Any:
    """GET against the Prometheus HTTP API."""
    url = f"{_PROM_BASE}{path}"
    auth = (_PROM_USER, _PROM_PASS) if _PROM_USER else None
    with httpx.Client(timeout=_TIMEOUT) as client:
        resp = client.get(url, params=params or {}, auth=auth)
        resp.raise_for_status()
        return resp.json()


def _error(msg: str, exc: Exception | None = None) -> dict[str, Any]:
    if exc:
        logger.error("%s: %s", msg, exc)
    return {"error": True, "message": msg, "detail": str(exc) if exc else None}


# ── Public tool functions ──────────────────────────────────────────────────────

def get_prometheus_alerts() -> dict[str, Any]:
    """
    Return all currently firing Prometheus alert rules.

    Queries the /api/v1/alerts endpoint and filters to firing state.
    Also returns pending and inactive counts for context.

    Returns:
        dict with 'firing' list (critical alerts you should act on),
        'pending' list, 'inactive_count', and overall 'healthy' bool.
    """
    try:
        data = _prom_get("/api/v1/alerts")
        if data.get("status") != "success":
            return _error(f"Prometheus returned non-success status: {data.get('status')}")

        all_alerts = data.get("data", {}).get("alerts", [])
        firing: list[dict[str, Any]] = []
        pending: list[dict[str, Any]] = []
        inactive_count = 0

        for alert in all_alerts:
            state = alert.get("state", "inactive")
            labels = alert.get("labels", {})
            annotations = alert.get("annotations", {})
            entry = {
                "name": labels.get("alertname", "unknown"),
                "state": state,
                "severity": labels.get("severity", "none"),
                "instance": labels.get("instance", ""),
                "job": labels.get("job", ""),
                "summary": annotations.get("summary", ""),
                "description": annotations.get("description", ""),
                "active_at": alert.get("activeAt", ""),
                "labels": labels,
            }
            if state == "firing":
                firing.append(entry)
            elif state == "pending":
                pending.append(entry)
            else:
                inactive_count += 1

        return {
            "firing": firing,
            "pending": pending,
            "firing_count": len(firing),
            "pending_count": len(pending),
            "inactive_count": inactive_count,
            "healthy": len(firing) == 0,
            "prometheus_host": f"{_PROM_HOST}:{_PROM_PORT}",
        }
    except Exception as exc:
        return _error("Failed to retrieve Prometheus alerts", exc)


def get_prometheus_targets() -> dict[str, Any]:
    """
    Return the health status of all Prometheus scrape targets.

    Useful for verifying that node_exporter and other exporters are
    being scraped successfully.

    Returns:
        dict with 'up' and 'down' lists of scrape targets, each containing
        job, instance, health state, and last scrape time.
    """
    try:
        data = _prom_get("/api/v1/targets")
        if data.get("status") != "success":
            return _error(f"Prometheus returned non-success status: {data.get('status')}")

        active = data.get("data", {}).get("activeTargets", [])
        up_targets: list[dict[str, Any]] = []
        down_targets: list[dict[str, Any]] = []

        for t in active:
            labels = t.get("labels", {})
            entry = {
                "job": labels.get("job", ""),
                "instance": labels.get("instance", ""),
                "health": t.get("health", "unknown"),
                "last_scrape": t.get("lastScrape", ""),
                "last_error": t.get("lastError", ""),
                "scrape_duration_ms": round(t.get("lastScrapeDuration", 0) * 1000, 2),
            }
            if t.get("health") == "up":
                up_targets.append(entry)
            else:
                down_targets.append(entry)

        return {
            "up": up_targets,
            "down": down_targets,
            "up_count": len(up_targets),
            "down_count": len(down_targets),
            "healthy": len(down_targets) == 0,
        }
    except Exception as exc:
        return _error("Failed to retrieve Prometheus scrape targets", exc)
