"""
TrueNAS SCALE API client for the Aegis cluster.

Communicates with TrueNAS (VM 200 on PROXMOX-1, 10.1.1.11) via the
REST API v2. Handles ZFS pool status, dataset inventory, alerts, and
NFS export checks.
"""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_HOST = os.getenv("TRUENAS_HOST", "10.1.1.11")
_API_KEY = os.getenv("TRUENAS_API_KEY", "")
_VERIFY_SSL = os.getenv("TRUENAS_VERIFY_SSL", "false").lower() != "false"
_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "30"))

_BASE_URL = f"https://{_HOST}/api/v2.0"


def _headers() -> dict[str, str]:
    """Return Authorization headers for TrueNAS API."""
    if not _API_KEY:
        raise RuntimeError("TRUENAS_API_KEY must be set in environment")
    return {
        "Authorization": f"Bearer {_API_KEY}",
        "Content-Type": "application/json",
    }


def _get(path: str) -> Any:
    """Perform a synchronous GET against the TrueNAS API."""
    url = f"{_BASE_URL}{path}"
    with httpx.Client(verify=_VERIFY_SSL, timeout=_TIMEOUT) as client:
        resp = client.get(url, headers=_headers())
        resp.raise_for_status()
        return resp.json()


def _error(msg: str, exc: Exception | None = None) -> dict[str, Any]:
    if exc:
        logger.error("%s: %s", msg, exc)
    return {"error": True, "message": msg, "detail": str(exc) if exc else None}


# ── Public tool functions ──────────────────────────────────────────────────────

def get_zfs_pools() -> dict[str, Any]:
    """
    Return status of all ZFS pools on TrueNAS (Tank, Backup, Archive).

    Queries the /pool endpoint and enriches with health, size, and
    free space information.

    Returns:
        dict with 'pools' list. Each entry has name, status (ONLINE/DEGRADED/
        FAULTED/OFFLINE), size_gb, allocated_gb, free_gb, fragmentation,
        and health_detail.
    """
    try:
        pools_raw = _get("/pool")
        pools: list[dict[str, Any]] = []
        for p in pools_raw:
            size = p.get("size", 0) or 0
            alloc = p.get("allocated", 0) or 0
            free = p.get("free", 0) or 0
            pools.append({
                "name": p.get("name", "unknown"),
                "id": p.get("id"),
                "status": p.get("status", "UNKNOWN"),
                "healthy": p.get("healthy", False),
                "size_gb": round(size / 1024**3, 2),
                "allocated_gb": round(alloc / 1024**3, 2),
                "free_gb": round(free / 1024**3, 2),
                "used_percent": round(alloc / max(size, 1) * 100, 1),
                "fragmentation": p.get("fragmentation", "0%"),
                "autotrim": p.get("autotrim", {}).get("parsed", "off"),
                "scan": {
                    "state": p.get("scan", {}).get("state", "unknown"),
                    "end_time": p.get("scan", {}).get("end_time", {}).get("$date", 0),
                    "errors": p.get("scan", {}).get("errors", 0),
                },
            })
        all_healthy = all(p["healthy"] for p in pools)
        return {
            "pools": pools,
            "pool_count": len(pools),
            "all_healthy": all_healthy,
            "truenas_host": _HOST,
        }
    except Exception as exc:
        return _error("Failed to retrieve ZFS pool status from TrueNAS", exc)


def get_zfs_datasets() -> dict[str, Any]:
    """
    List all ZFS datasets with used and available space.

    Returns:
        dict with 'datasets' list. Each entry has name, pool, type,
        used_gb, available_gb, referenced_gb, mountpoint, and compression.
    """
    try:
        datasets_raw = _get("/pool/dataset?limit=200")
        datasets: list[dict[str, Any]] = []
        for d in datasets_raw:
            def _gb(key: str) -> float:
                val = d.get(key, {})
                raw = val.get("rawvalue", "0") if isinstance(val, dict) else str(val)
                try:
                    return round(int(raw) / 1024**3, 3)
                except (ValueError, TypeError):
                    return 0.0

            datasets.append({
                "name": d.get("name", ""),
                "pool": d.get("pool", ""),
                "type": d.get("type", "FILESYSTEM"),
                "used_gb": _gb("used"),
                "available_gb": _gb("available"),
                "referenced_gb": _gb("referenced"),
                "mountpoint": d.get("mountpoint", "none"),
                "compression": d.get("compression", {}).get("value", "off")
                    if isinstance(d.get("compression"), dict)
                    else d.get("compression", "off"),
                "encrypted": d.get("encrypted", False),
                "children_count": len(d.get("children", [])),
            })
        return {
            "datasets": datasets,
            "count": len(datasets),
        }
    except Exception as exc:
        return _error("Failed to retrieve ZFS datasets from TrueNAS", exc)


def get_truenas_alerts() -> dict[str, Any]:
    """
    Retrieve active TrueNAS alerts and warnings.

    Queries the /alert/list endpoint for any unacknowledged alerts.

    Returns:
        dict with 'alerts' list. Each entry has level (INFO/WARNING/CRITICAL),
        message, datetime, and dismissed bool. Also includes 'critical_count'
        and 'warning_count' summary fields.
    """
    try:
        alerts_raw = _get("/alert/list")
        alerts: list[dict[str, Any]] = []
        for a in alerts_raw:
            alerts.append({
                "id": a.get("id", ""),
                "level": a.get("level", "INFO"),
                "message": a.get("formatted", a.get("args", {}).get("text", "Unknown alert")),
                "source": a.get("source", ""),
                "datetime": a.get("datetime", {}).get("$date", 0)
                    if isinstance(a.get("datetime"), dict)
                    else a.get("datetime", 0),
                "dismissed": a.get("dismissed", False),
                "one_shot": a.get("one_shot", False),
            })
        critical = [a for a in alerts if a["level"] == "CRITICAL" and not a["dismissed"]]
        warnings = [a for a in alerts if a["level"] == "WARNING" and not a["dismissed"]]
        return {
            "alerts": alerts,
            "total_count": len(alerts),
            "critical_count": len(critical),
            "warning_count": len(warnings),
            "healthy": len(critical) == 0,
        }
    except Exception as exc:
        return _error("Failed to retrieve TrueNAS alerts", exc)
