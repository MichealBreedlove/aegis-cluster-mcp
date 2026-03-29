"""
Wazuh API client for the Aegis cluster.

Communicates with the Wazuh manager (10.1.1.26:55000) to retrieve
agent health and recent security alerts.
"""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_HOST = os.getenv("WAZUH_HOST", "10.1.1.26")
_PORT = int(os.getenv("WAZUH_PORT", "55000"))
_USER = os.getenv("WAZUH_USER", "wazuh")
_PASSWORD = os.getenv("WAZUH_PASSWORD", "")
_VERIFY_SSL = os.getenv("WAZUH_VERIFY_SSL", "false").lower() != "false"
_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "30"))

_BASE_URL = f"https://{_HOST}:{_PORT}"

# Module-level token cache (refreshed on expiry)
_token_cache: dict[str, str] = {}


def _get_token() -> str:
    """Authenticate and return a JWT token for subsequent API calls."""
    if "token" in _token_cache:
        return _token_cache["token"]
    if not _PASSWORD:
        raise RuntimeError("WAZUH_PASSWORD must be set in environment")
    with httpx.Client(verify=_VERIFY_SSL, timeout=_TIMEOUT) as client:
        resp = client.post(
            f"{_BASE_URL}/security/user/authenticate",
            auth=(_USER, _PASSWORD),
        )
        resp.raise_for_status()
        token = resp.json().get("data", {}).get("token", "")
        if not token:
            raise RuntimeError("Wazuh authentication returned empty token")
        _token_cache["token"] = token
        return token


def _clear_token() -> None:
    """Clear cached token (called on 401 to force re-auth)."""
    _token_cache.clear()


def _get(path: str, params: dict | None = None) -> Any:
    """Authenticated GET against the Wazuh API, with one token refresh retry."""
    for attempt in range(2):
        try:
            token = _get_token()
            with httpx.Client(verify=_VERIFY_SSL, timeout=_TIMEOUT) as client:
                resp = client.get(
                    f"{_BASE_URL}{path}",
                    headers={"Authorization": f"Bearer {token}"},
                    params=params or {},
                )
                if resp.status_code == 401 and attempt == 0:
                    _clear_token()
                    continue
                resp.raise_for_status()
                return resp.json()
        except httpx.HTTPStatusError:
            if attempt == 0:
                _clear_token()
            else:
                raise
    return {}


def _error(msg: str, exc: Exception | None = None) -> dict[str, Any]:
    if exc:
        logger.error("%s: %s", msg, exc)
    return {"error": True, "message": msg, "detail": str(exc) if exc else None}


# ── Public tool functions ──────────────────────────────────────────────────────

def get_wazuh_agents() -> dict[str, Any]:
    """
    List all Wazuh agents and their connection/health status.

    Returns:
        dict with 'agents' list. Each entry has id, name, ip, os_name,
        status (active/disconnected/never_connected), last_keepalive,
        and version. Also includes summary counts.
    """
    try:
        data = _get("/agents", params={"limit": 500})
        raw_agents = data.get("data", {}).get("affected_items", [])
        agents: list[dict[str, Any]] = []
        for a in raw_agents:
            os_info = a.get("os", {}) or {}
            agents.append({
                "id": a.get("id", ""),
                "name": a.get("name", ""),
                "ip": a.get("ip", ""),
                "status": a.get("status", "unknown"),
                "os_name": f"{os_info.get('name', '')} {os_info.get('version', '')}".strip(),
                "os_platform": os_info.get("platform", ""),
                "version": a.get("version", ""),
                "last_keepalive": a.get("lastKeepAlive", ""),
                "node_name": a.get("node_name", ""),
                "group": a.get("group", []),
            })

        active = [a for a in agents if a["status"] == "active"]
        disconnected = [a for a in agents if a["status"] == "disconnected"]
        never_connected = [a for a in agents if a["status"] == "never_connected"]

        return {
            "agents": agents,
            "total": len(agents),
            "active_count": len(active),
            "disconnected_count": len(disconnected),
            "never_connected_count": len(never_connected),
            "healthy": len(disconnected) == 0,
        }
    except Exception as exc:
        return _error("Failed to retrieve Wazuh agent list", exc)


def get_recent_alerts(hours: int = 24) -> dict[str, Any]:
    """
    Return recent Wazuh security alerts from the last N hours.

    Args:
        hours: How many hours back to look (default 24). Max 168 (1 week).

    Returns:
        dict with 'alerts' list (most recent first). Each entry has
        timestamp, agent_name, agent_ip, rule_id, rule_description,
        rule_level (0-15), groups list, and full_log snippet.
        Also includes counts by severity level.
    """
    hours = max(1, min(hours, 168))  # clamp to 1h–7d

    try:
        # Wazuh API uses Elasticsearch-style queries against /alerts
        from datetime import datetime, timezone, timedelta
        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
        cutoff_str = cutoff.strftime("%Y-%m-%dT%H:%M:%SZ")

        data = _get(
            "/alerts",
            params={
                "limit": 500,
                "sort": "-timestamp",
                "q": f"timestamp>{cutoff_str}",
            },
        )
        raw = data.get("data", {}).get("affected_items", [])
        alerts: list[dict[str, Any]] = []
        for a in raw:
            rule = a.get("rule", {}) or {}
            agent = a.get("agent", {}) or {}
            alerts.append({
                "timestamp": a.get("timestamp", ""),
                "agent_id": agent.get("id", ""),
                "agent_name": agent.get("name", ""),
                "agent_ip": agent.get("ip", ""),
                "rule_id": rule.get("id", ""),
                "rule_description": rule.get("description", ""),
                "rule_level": rule.get("level", 0),
                "rule_groups": rule.get("groups", []),
                "location": a.get("location", ""),
                "full_log": (a.get("full_log", "") or "")[:500],
            })

        # Severity buckets: 0-3 low, 4-7 medium, 8-11 high, 12-15 critical
        critical = [a for a in alerts if a["rule_level"] >= 12]
        high = [a for a in alerts if 8 <= a["rule_level"] < 12]
        medium = [a for a in alerts if 4 <= a["rule_level"] < 8]
        low = [a for a in alerts if a["rule_level"] < 4]

        return {
            "alerts": alerts,
            "total": len(alerts),
            "hours": hours,
            "critical_count": len(critical),
            "high_count": len(high),
            "medium_count": len(medium),
            "low_count": len(low),
            "has_critical": len(critical) > 0,
        }
    except Exception as exc:
        return _error(f"Failed to retrieve Wazuh alerts for last {hours}h", exc)
