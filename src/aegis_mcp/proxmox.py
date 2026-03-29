"""
Proxmox API client for the Aegis cluster.

Communicates with all three Proxmox nodes (Nova/Mira/Orin) via proxmoxer.
All credentials are loaded from environment variables.
"""

from __future__ import annotations

import logging
import os
from typing import Any

logger = logging.getLogger(__name__)

# Node name → hostname mapping
NODE_HOSTS: dict[str, str] = {
    "nova": os.getenv("PROXMOX_NOVA_HOST", "10.1.1.2"),
    "mira": os.getenv("PROXMOX_MIRA_HOST", "10.1.1.4"),
    "orin": os.getenv("PROXMOX_ORIN_HOST", "10.1.1.5"),
}

_PORT = int(os.getenv("PROXMOX_PORT", "8006"))
_TOKEN_ID = os.getenv("PROXMOX_TOKEN_ID", "")
_TOKEN_SECRET = os.getenv("PROXMOX_TOKEN_SECRET", "")
_VERIFY_SSL = os.getenv("PROXMOX_VERIFY_SSL", "false").lower() != "false"


def _get_client(node: str) -> Any:
    """Return an authenticated proxmoxer client for the given node name."""
    try:
        from proxmoxer import ProxmoxAPI
    except ImportError as exc:
        raise RuntimeError("proxmoxer is not installed: pip install proxmoxer") from exc

    host = NODE_HOSTS.get(node.lower())
    if not host:
        raise ValueError(f"Unknown node '{node}'. Valid nodes: {list(NODE_HOSTS)}")
    if not _TOKEN_ID or not _TOKEN_SECRET:
        raise RuntimeError(
            "PROXMOX_TOKEN_ID and PROXMOX_TOKEN_SECRET must be set in environment"
        )

    # Split "user@realm!tokenid" → user="user@realm", token_name="tokenid"
    if "!" in _TOKEN_ID:
        user_part, token_name = _TOKEN_ID.rsplit("!", 1)
    else:
        user_part, token_name = _TOKEN_ID, _TOKEN_ID

    return ProxmoxAPI(
        host,
        port=_PORT,
        user=user_part,
        token_name=token_name,
        token_value=_TOKEN_SECRET,
        verify_ssl=_VERIFY_SSL,
        timeout=int(os.getenv("HTTP_TIMEOUT", "30")),
    )


def _error(msg: str, exc: Exception | None = None) -> dict[str, Any]:
    """Standardised error response."""
    if exc:
        logger.error("%s: %s", msg, exc)
    return {"error": True, "message": msg, "detail": str(exc) if exc else None}


# ── Public tool functions ──────────────────────────────────────────────────────

def get_cluster_health() -> dict[str, Any]:
    """
    Return an aggregate health snapshot across all three Proxmox nodes.

    Queries Nova, Mira, and Orin in sequence and collects CPU, memory,
    disk usage, uptime, and overall node status.

    Returns:
        dict with keys for each node (nova, mira, orin) containing their
        status dicts, plus a top-level 'healthy' bool if all nodes are online.
    """
    result: dict[str, Any] = {"nodes": {}, "healthy": True}
    for node_name in NODE_HOSTS:
        status = get_node_status(node_name)
        result["nodes"][node_name] = status
        if status.get("error"):
            result["healthy"] = False
    return result


def get_node_status(node: str) -> dict[str, Any]:
    """
    Return detailed status for a single Proxmox node.

    Args:
        node: Node name — one of 'nova', 'mira', 'orin'.

    Returns:
        dict containing cpu (float 0-1), mem_used_gb, mem_total_gb,
        disk_used_gb, disk_total_gb, uptime_seconds, status str, node str.
    """
    try:
        px = _get_client(node)
        # Proxmox node name inside the cluster may differ from our alias
        nodes_list = px.nodes.get()
        # Find by matching IP or just use the first if only one
        pve_node = nodes_list[0]["node"] if nodes_list else node

        # Try to find matching node by iterating
        target_node = pve_node
        for n in nodes_list:
            if n["node"].lower() in (node.lower(), node.lower().replace("proxmox-", "")):
                target_node = n["node"]
                break

        status = px.nodes(target_node).status.get()
        mem = status.get("memory", {})
        disk = status.get("rootfs", {})
        return {
            "node": node,
            "pve_node": target_node,
            "status": "online",
            "cpu": round(status.get("cpu", 0), 4),
            "cpu_count": status.get("cpuinfo", {}).get("cpus", 0),
            "mem_used_gb": round(mem.get("used", 0) / 1024**3, 2),
            "mem_total_gb": round(mem.get("total", 0) / 1024**3, 2),
            "mem_percent": round(mem.get("used", 0) / max(mem.get("total", 1), 1) * 100, 1),
            "disk_used_gb": round(disk.get("used", 0) / 1024**3, 2),
            "disk_total_gb": round(disk.get("total", 0) / 1024**3, 2),
            "uptime_seconds": status.get("uptime", 0),
            "uptime_days": round(status.get("uptime", 0) / 86400, 1),
            "pve_version": status.get("pveversion", "unknown"),
            "kernel": status.get("kversion", "unknown"),
        }
    except Exception as exc:
        return _error(f"Failed to get status for node '{node}'", exc)


def get_proxmox_alerts() -> dict[str, Any]:
    """
    Scan all three nodes for VMs or containers in an error/stopped/unknown state.

    Returns:
        dict with 'alerts' list of any VMs not in 'running' or 'stopped' by choice,
        and 'node_errors' for any nodes that could not be queried.
    """
    alerts: list[dict[str, Any]] = []
    node_errors: list[dict[str, Any]] = []

    for node_name in NODE_HOSTS:
        vms_result = list_vms(node_name)
        if vms_result.get("error"):
            node_errors.append({"node": node_name, "error": vms_result["message"]})
            continue
        for vm in vms_result.get("vms", []):
            status = vm.get("status", "")
            if status not in ("running", "stopped"):
                alerts.append({
                    "node": node_name,
                    "vmid": vm.get("vmid"),
                    "name": vm.get("name"),
                    "type": vm.get("type"),
                    "status": status,
                    "severity": "warning",
                })
    return {
        "alerts": alerts,
        "alert_count": len(alerts),
        "node_errors": node_errors,
        "healthy": len(alerts) == 0 and len(node_errors) == 0,
    }


def list_vms(node: str) -> dict[str, Any]:
    """
    List all VMs and containers on the given node with their current status.

    Args:
        node: Node name — one of 'nova', 'mira', 'orin'.

    Returns:
        dict with 'vms' list. Each entry has vmid, name, type (qemu/lxc),
        status, cpu, mem_mb, disk_gb, uptime_seconds.
    """
    try:
        px = _get_client(node)
        nodes_list = px.nodes.get()
        target_node = nodes_list[0]["node"] if nodes_list else node
        for n in nodes_list:
            if n["node"].lower() in (node.lower(),):
                target_node = n["node"]
                break

        vms: list[dict[str, Any]] = []

        # QEMU VMs
        try:
            for vm in px.nodes(target_node).qemu.get():
                vms.append({
                    "vmid": vm["vmid"],
                    "name": vm.get("name", f"vm-{vm['vmid']}"),
                    "type": "qemu",
                    "status": vm.get("status", "unknown"),
                    "cpu": round(vm.get("cpu", 0), 4),
                    "mem_mb": round(vm.get("mem", 0) / 1024**2, 1),
                    "disk_gb": round(vm.get("disk", 0) / 1024**3, 2),
                    "uptime_seconds": vm.get("uptime", 0),
                })
        except Exception as exc:
            logger.warning("Could not list QEMU VMs on %s: %s", node, exc)

        # LXC containers
        try:
            for ct in px.nodes(target_node).lxc.get():
                vms.append({
                    "vmid": ct["vmid"],
                    "name": ct.get("name", f"ct-{ct['vmid']}"),
                    "type": "lxc",
                    "status": ct.get("status", "unknown"),
                    "cpu": round(ct.get("cpu", 0), 4),
                    "mem_mb": round(ct.get("mem", 0) / 1024**2, 1),
                    "disk_gb": round(ct.get("disk", 0) / 1024**3, 2),
                    "uptime_seconds": ct.get("uptime", 0),
                })
        except Exception as exc:
            logger.warning("Could not list LXC containers on %s: %s", node, exc)

        vms.sort(key=lambda v: v["vmid"])
        return {"node": node, "vms": vms, "count": len(vms)}
    except Exception as exc:
        return _error(f"Failed to list VMs on node '{node}'", exc)


def get_vm_status(node: str, vmid: int) -> dict[str, Any]:
    """
    Return detailed runtime status for a specific VM or container.

    Args:
        node: Node name — one of 'nova', 'mira', 'orin'.
        vmid: Proxmox VM/CT ID (integer).

    Returns:
        dict with detailed CPU, memory, network I/O, disk I/O, and config info.
    """
    try:
        px = _get_client(node)
        nodes_list = px.nodes.get()
        target_node = nodes_list[0]["node"] if nodes_list else node
        for n in nodes_list:
            if n["node"].lower() == node.lower():
                target_node = n["node"]
                break

        # Determine type
        vm_type = "qemu"
        try:
            px.nodes(target_node).qemu(vmid).status.current.get()
        except Exception:
            vm_type = "lxc"

        endpoint = px.nodes(target_node).qemu(vmid) if vm_type == "qemu" else px.nodes(target_node).lxc(vmid)
        status = endpoint.status.current.get()
        config = endpoint.config.get()

        mem = status.get("mem", 0)
        maxmem = status.get("maxmem", 1)

        return {
            "node": node,
            "vmid": vmid,
            "type": vm_type,
            "name": status.get("name", config.get("name", f"{vm_type}-{vmid}")),
            "status": status.get("status", "unknown"),
            "cpu": round(status.get("cpu", 0), 4),
            "cpus": status.get("cpus", config.get("cores", 1)),
            "mem_used_mb": round(mem / 1024**2, 1),
            "mem_total_mb": round(maxmem / 1024**2, 1),
            "mem_percent": round(mem / max(maxmem, 1) * 100, 1),
            "disk_read_mb": round(status.get("diskread", 0) / 1024**2, 2),
            "disk_write_mb": round(status.get("diskwrite", 0) / 1024**2, 2),
            "net_in_mb": round(status.get("netin", 0) / 1024**2, 2),
            "net_out_mb": round(status.get("netout", 0) / 1024**2, 2),
            "uptime_seconds": status.get("uptime", 0),
            "uptime_days": round(status.get("uptime", 0) / 86400, 1),
            "ha_state": status.get("ha", {}).get("state", "none"),
        }
    except Exception as exc:
        return _error(f"Failed to get status for VM {vmid} on '{node}'", exc)


def restart_vm(node: str, vmid: int, confirm: bool = False) -> dict[str, Any]:
    """
    Restart (reboot) a VM or container on the given node.

    This is a destructive operation. You MUST pass confirm=True to proceed.
    The function will return an error dict if confirm is False or not provided.

    Args:
        node: Node name — one of 'nova', 'mira', 'orin'.
        vmid: Proxmox VM/CT ID (integer).
        confirm: Must be True to actually execute the restart.

    Returns:
        dict with 'task_id' on success, or 'error' with message if not confirmed
        or if the restart fails.
    """
    if not confirm:
        return {
            "error": True,
            "message": (
                f"Restart of VM {vmid} on {node} requires confirm=True. "
                "Re-call with confirm=True to proceed."
            ),
            "vmid": vmid,
            "node": node,
            "action": "restart",
            "confirmed": False,
        }

    try:
        px = _get_client(node)
        nodes_list = px.nodes.get()
        target_node = nodes_list[0]["node"] if nodes_list else node
        for n in nodes_list:
            if n["node"].lower() == node.lower():
                target_node = n["node"]
                break

        # Determine type
        vm_type = "qemu"
        try:
            px.nodes(target_node).qemu(vmid).status.current.get()
        except Exception:
            vm_type = "lxc"

        if vm_type == "qemu":
            task_id = px.nodes(target_node).qemu(vmid).status.reboot.post()
        else:
            task_id = px.nodes(target_node).lxc(vmid).status.reboot.post()

        logger.warning("Restart initiated for VM %s on %s (task: %s)", vmid, node, task_id)
        return {
            "success": True,
            "node": node,
            "vmid": vmid,
            "type": vm_type,
            "task_id": task_id,
            "action": "restart",
            "message": f"Restart task queued for VM {vmid} on {node}",
        }
    except Exception as exc:
        return _error(f"Failed to restart VM {vmid} on '{node}'", exc)


def get_vm_logs(node: str, vmid: int) -> dict[str, Any]:
    """
    Retrieve recent Proxmox task log entries related to a VM or container.

    Args:
        node: Node name — one of 'nova', 'mira', 'orin'.
        vmid: Proxmox VM/CT ID (integer).

    Returns:
        dict with 'tasks' list (most recent first), each entry containing
        upid, type, status, starttime, endtime, user.
    """
    try:
        px = _get_client(node)
        nodes_list = px.nodes.get()
        target_node = nodes_list[0]["node"] if nodes_list else node
        for n in nodes_list:
            if n["node"].lower() == node.lower():
                target_node = n["node"]
                break

        all_tasks = px.nodes(target_node).tasks.get(limit=100)
        vm_tasks = [
            t for t in all_tasks
            if str(t.get("id", "")) == str(vmid)
        ][:20]

        return {
            "node": node,
            "vmid": vmid,
            "tasks": [
                {
                    "upid": t.get("upid", ""),
                    "type": t.get("type", ""),
                    "status": t.get("status", ""),
                    "starttime": t.get("starttime", 0),
                    "endtime": t.get("endtime", 0),
                    "user": t.get("user", ""),
                }
                for t in vm_tasks
            ],
            "count": len(vm_tasks),
        }
    except Exception as exc:
        return _error(f"Failed to get task logs for VM {vmid} on '{node}'", exc)
