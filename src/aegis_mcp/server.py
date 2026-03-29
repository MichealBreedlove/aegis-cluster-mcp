"""
Aegis Cluster MCP Server — main entry point.

Registers all 20+ tools with the MCP framework and starts the server.
Run with: aegis-mcp  (stdio transport, for use with Claude Code)
"""

from __future__ import annotations

import logging
import os
import sys
from typing import Any

# Load .env from config/ directory if present
try:
    from dotenv import load_dotenv
    _env_paths = [
        os.path.join(os.path.dirname(__file__), "..", "..", "config", ".env"),
        os.path.join(os.path.dirname(__file__), "..", "..", ".env"),
    ]
    for _p in _env_paths:
        if os.path.exists(_p):
            load_dotenv(_p)
            break
except ImportError:
    pass  # python-dotenv optional; env vars must be set externally

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

# ── Lazy-import cluster modules so missing deps don't crash server start ──────
from aegis_mcp import proxmox, truenas, opnsense, prometheus, wazuh, ssh_health

_LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
logging.basicConfig(
    stream=sys.stderr,
    level=getattr(logging, _LOG_LEVEL, logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

server = Server("aegis-cluster-mcp")


# ── Tool schema helpers ────────────────────────────────────────────────────────

def _tool(name: str, description: str, properties: dict, required: list[str] | None = None) -> Tool:
    return Tool(
        name=name,
        description=description,
        inputSchema={
            "type": "object",
            "properties": properties,
            "required": required or [],
        },
    )


NODE_PARAM = {"type": "string", "description": "Proxmox node: nova, mira, or orin", "enum": ["nova", "mira", "orin"]}
VMID_PARAM = {"type": "integer", "description": "Proxmox VM or container ID"}
AGENT_PARAM = {"type": "string", "description": "OpenClaw agent: nova, mira, or orin", "enum": ["nova", "mira", "orin"]}


# ── Tool registry ──────────────────────────────────────────────────────────────

TOOLS: list[Tool] = [
    # Cluster Health
    _tool("get_cluster_health", "Get health snapshot of all 3 Proxmox nodes (Nova/Mira/Orin)", {}),
    _tool("get_node_status", "Get CPU, memory, disk, and uptime for a specific Proxmox node", {"node": NODE_PARAM}, ["node"]),
    _tool("get_proxmox_alerts", "Scan all nodes for VMs/CTs in error or unexpected state", {}),

    # VM / Container Management
    _tool("list_vms", "List all VMs and containers on a Proxmox node with status", {"node": NODE_PARAM}, ["node"]),
    _tool("get_vm_status", "Get detailed runtime status for a specific VM or container",
          {"node": NODE_PARAM, "vmid": VMID_PARAM}, ["node", "vmid"]),
    _tool("restart_vm", "Restart a VM or container (requires confirm=true)",
          {"node": NODE_PARAM, "vmid": VMID_PARAM,
           "confirm": {"type": "boolean", "description": "Must be true to execute restart"}},
          ["node", "vmid"]),
    _tool("get_vm_logs", "Get recent Proxmox task logs for a VM or container",
          {"node": NODE_PARAM, "vmid": VMID_PARAM}, ["node", "vmid"]),

    # Storage / ZFS
    _tool("get_zfs_pools", "Get status and space usage for all ZFS pools on TrueNAS (Tank/Backup/Archive)", {}),
    _tool("get_zfs_datasets", "List all ZFS datasets with used/available space", {}),
    _tool("get_truenas_alerts", "Get active alerts and warnings from TrueNAS", {}),
    _tool("check_nfs_mounts", "Verify NFS mounts on Nova are healthy (/mnt/openclaw, /mnt/openclaw-shared)", {}),

    # OpenClaw Agent Health
    _tool("get_agent_status", "Check if OpenClaw agent is running on nova/mira/orin agent VMs", {}),
    _tool("get_agent_logs", "Get recent OpenClaw agent logs from a specific agent VM",
          {"agent": AGENT_PARAM}, ["agent"]),

    # Network
    _tool("get_opnsense_status", "Get OPNsense firewall status: interfaces, gateways, system info", {}),
    _tool("get_dns_entries", "List custom DNS host overrides configured in OPNsense Unbound", {}),
    _tool("get_prometheus_alerts", "Get all currently firing Prometheus alert rules", {}),
    _tool("get_prometheus_targets", "Get health status of all Prometheus scrape targets", {}),

    # Security
    _tool("get_wazuh_agents", "List all Wazuh agents and their connection health across the cluster", {}),
    _tool("get_recent_alerts", "Get recent Wazuh security alerts",
          {"hours": {"type": "integer", "description": "Hours to look back (default 24, max 168)", "default": 24}}),
]


@server.list_tools()
async def list_tools() -> list[Tool]:
    """Return the full list of available tools."""
    return TOOLS


@server.call_tool()
async def call_tool(name: str, arguments: dict[str, Any]) -> list[TextContent]:
    """
    Dispatch a tool call to the appropriate cluster module and return results.

    All results are serialized as JSON text content.
    """
    import json

    result: dict[str, Any]

    try:
        # ── Cluster Health ──────────────────────────────────────────────────
        if name == "get_cluster_health":
            result = proxmox.get_cluster_health()

        elif name == "get_node_status":
            result = proxmox.get_node_status(arguments["node"])

        elif name == "get_proxmox_alerts":
            result = proxmox.get_proxmox_alerts()

        # ── VM / Container Management ───────────────────────────────────────
        elif name == "list_vms":
            result = proxmox.list_vms(arguments["node"])

        elif name == "get_vm_status":
            result = proxmox.get_vm_status(arguments["node"], int(arguments["vmid"]))

        elif name == "restart_vm":
            result = proxmox.restart_vm(
                arguments["node"],
                int(arguments["vmid"]),
                confirm=bool(arguments.get("confirm", False)),
            )

        elif name == "get_vm_logs":
            result = proxmox.get_vm_logs(arguments["node"], int(arguments["vmid"]))

        # ── Storage / ZFS ───────────────────────────────────────────────────
        elif name == "get_zfs_pools":
            result = truenas.get_zfs_pools()

        elif name == "get_zfs_datasets":
            result = truenas.get_zfs_datasets()

        elif name == "get_truenas_alerts":
            result = truenas.get_truenas_alerts()

        elif name == "check_nfs_mounts":
            result = ssh_health.check_nfs_mounts()

        # ── OpenClaw Agent Health ───────────────────────────────────────────
        elif name == "get_agent_status":
            result = ssh_health.get_agent_status()

        elif name == "get_agent_logs":
            result = ssh_health.get_agent_logs(arguments["agent"])

        # ── Network ─────────────────────────────────────────────────────────
        elif name == "get_opnsense_status":
            result = opnsense.get_opnsense_status()

        elif name == "get_dns_entries":
            result = opnsense.get_dns_entries()

        elif name == "get_prometheus_alerts":
            result = prometheus.get_prometheus_alerts()

        elif name == "get_prometheus_targets":
            result = prometheus.get_prometheus_targets()

        # ── Security ─────────────────────────────────────────────────────────
        elif name == "get_wazuh_agents":
            result = wazuh.get_wazuh_agents()

        elif name == "get_recent_alerts":
            hours = int(arguments.get("hours", 24))
            result = wazuh.get_recent_alerts(hours=hours)

        else:
            result = {"error": True, "message": f"Unknown tool: {name}"}

    except Exception as exc:
        logger.exception("Unhandled error in tool '%s'", name)
        result = {
            "error": True,
            "message": f"Internal error in tool '{name}': {exc}",
            "detail": str(exc),
        }

    return [TextContent(type="text", text=json.dumps(result, indent=2, default=str))]


def main() -> None:
    """Entry point — run the MCP server over stdio."""
    import asyncio

    logger.info("Starting aegis-cluster-mcp server (20 tools registered)")

    async def _run() -> None:
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options())

    asyncio.run(_run())


if __name__ == "__main__":
    main()
