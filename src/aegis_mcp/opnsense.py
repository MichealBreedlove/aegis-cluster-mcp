"""
OPNsense API client for the Aegis cluster.

Communicates with the OPNsense firewall/gateway (10.1.1.1) via the
REST API using API key + secret authentication.
"""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_HOST = os.getenv("OPNSENSE_HOST", "10.1.1.1")
_API_KEY = os.getenv("OPNSENSE_API_KEY", "")
_API_SECRET = os.getenv("OPNSENSE_API_SECRET", "")
_VERIFY_SSL = os.getenv("OPNSENSE_VERIFY_SSL", "false").lower() != "false"
_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "30"))

_BASE_URL = f"https://{_HOST}/api"


def _get(path: str) -> Any:
    """Perform a GET against the OPNsense API with key/secret basic auth."""
    if not _API_KEY or not _API_SECRET:
        raise RuntimeError(
            "OPNSENSE_API_KEY and OPNSENSE_API_SECRET must be set in environment"
        )
    url = f"{_BASE_URL}{path}"
    with httpx.Client(verify=_VERIFY_SSL, timeout=_TIMEOUT) as client:
        resp = client.get(url, auth=(_API_KEY, _API_SECRET))
        resp.raise_for_status()
        return resp.json()


def _error(msg: str, exc: Exception | None = None) -> dict[str, Any]:
    if exc:
        logger.error("%s: %s", msg, exc)
    return {"error": True, "message": msg, "detail": str(exc) if exc else None}


# ── Public tool functions ──────────────────────────────────────────────────────

def get_opnsense_status() -> dict[str, Any]:
    """
    Return overall OPNsense firewall health: system info, interface states,
    and gateway status.

    Returns:
        dict with firmware_version, cpu_usage, mem_used_percent,
        interfaces list (name, status, ip, mac), gateways list,
        and uptime.
    """
    result: dict[str, Any] = {"host": _HOST}

    # System info
    try:
        info = _get("/core/system/status")
        result["cpu_usage"] = info.get("cpu-usage", "unknown")
        result["mem_used_percent"] = info.get("memory-usage", {}).get("used-percent", 0)
        result["uptime"] = info.get("uptime", "unknown")
        result["hostname"] = info.get("hostname", "OPNsense")
    except Exception as exc:
        logger.warning("Could not fetch OPNsense system status: %s", exc)
        result["system_error"] = str(exc)

    # Firmware version
    try:
        fw = _get("/core/firmware/info")
        result["firmware_version"] = fw.get("product_version", "unknown")
        result["product_name"] = fw.get("product_name", "OPNsense")
    except Exception as exc:
        logger.warning("Could not fetch OPNsense firmware info: %s", exc)
        result["firmware_version"] = "unknown"

    # Interface status
    try:
        ifaces_raw = _get("/diagnostics/interface/getInterfaceStatistics")
        interfaces: list[dict[str, Any]] = []
        for name, data in (ifaces_raw.get("statistics", {}) or {}).items():
            interfaces.append({
                "name": name,
                "description": data.get("interface", name),
                "bytes_in": data.get("bytes received", 0),
                "bytes_out": data.get("bytes transmitted", 0),
                "errors_in": data.get("input errors", 0),
                "errors_out": data.get("output errors", 0),
            })
        result["interfaces"] = interfaces
        result["interface_count"] = len(interfaces)
    except Exception as exc:
        logger.warning("Could not fetch OPNsense interface stats: %s", exc)
        result["interfaces"] = []

    # Gateway status
    try:
        gw = _get("/routes/gateway/status")
        gateways: list[dict[str, Any]] = []
        for item in gw.get("items", []):
            gateways.append({
                "name": item.get("name", ""),
                "address": item.get("address", ""),
                "status": item.get("status", "unknown"),
                "loss": item.get("loss", "0%"),
                "delay": item.get("delay", "0.0ms"),
            })
        result["gateways"] = gateways
    except Exception as exc:
        logger.warning("Could not fetch OPNsense gateway status: %s", exc)
        result["gateways"] = []

    return result


def get_dns_entries() -> dict[str, Any]:
    """
    Return custom DNS host overrides configured in OPNsense Unbound.

    Returns:
        dict with 'entries' list. Each entry has hostname, domain,
        ip_address, and description.
    """
    try:
        raw = _get("/unbound/settings/searchHostOverride")
        rows = raw.get("rows", [])
        entries: list[dict[str, Any]] = []
        for row in rows:
            entries.append({
                "hostname": row.get("host", ""),
                "domain": row.get("domain", ""),
                "ip_address": row.get("ip", ""),
                "description": row.get("description", ""),
                "enabled": row.get("enabled", "1") == "1",
            })
        return {
            "entries": entries,
            "count": len(entries),
        }
    except Exception as exc:
        return _error("Failed to retrieve DNS host overrides from OPNsense", exc)
