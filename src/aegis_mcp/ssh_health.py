"""
SSH-based health checks for the Aegis cluster.

Verifies OpenClaw agent process health on nova/mira/orin agent VMs,
and NFS mount health on Nova (the recurring watchdog check).

Uses paramiko for SSH connections. All connection parameters come from
environment variables.
"""

from __future__ import annotations

import logging
import os
import shlex
import socket
from typing import Any

logger = logging.getLogger(__name__)

_AGENT_HOSTS: dict[str, str] = {
    "nova": os.getenv("AGENT_NOVA_HOST", "10.1.20.21"),
    "mira": os.getenv("AGENT_MIRA_HOST", "10.1.20.22"),
    "orin": os.getenv("AGENT_ORIN_HOST", "10.1.20.23"),
}

_SSH_USER = os.getenv("AGENT_SSH_USER", "openclaw")
_SSH_KEY_PATH = os.getenv("AGENT_SSH_KEY_PATH", "")
_SSH_PASSWORD = os.getenv("AGENT_SSH_PASSWORD", "")
_SSH_PORT = int(os.getenv("AGENT_SSH_PORT", "22"))
_SSH_TIMEOUT = int(os.getenv("SSH_TIMEOUT", "10"))

_NFS_NOVA_HOST = os.getenv("NFS_NOVA_HOST", "10.1.1.2")
_NFS_MOUNT_OPENCLAW = os.getenv("NFS_MOUNT_OPENCLAW", "/mnt/openclaw")
_NFS_MOUNT_SHARED = os.getenv("NFS_MOUNT_SHARED", "/mnt/openclaw-shared")
_NFS_SERVER = os.getenv("NFS_SERVER", "10.1.40.11")

# ── Fixed agent commands (no user input) ────────────────────────────────────
_CMD_SVC = (
    "systemctl is-active openclaw 2>/dev/null || "
    "systemctl is-active openclaw-agent 2>/dev/null || "
    "echo service-not-found"
)
_CMD_PROC = "pgrep -c -f openclaw 2>/dev/null || echo 0"
_CMD_LOG5 = "journalctl -u openclaw -u openclaw-agent --no-pager -n 5 2>/dev/null | tail -5"
_CMD_LOG50 = (
    "journalctl -u openclaw -u openclaw-agent --no-pager -n 50 2>/dev/null || "
    "tail -50 /var/log/openclaw/agent.log 2>/dev/null || "
    "echo no-log-source"
)

# ── NFS check commands — paths injected via shlex.quote for safety ───────────

def _cmd_mountcheck(path: str) -> str:
    """Build a safe mount-check command for the given path."""
    safe = shlex.quote(path)
    return f"findmnt -n -o FSTYPE,SOURCE {safe} 2>/dev/null | head -1"


def _cmd_readcheck(path: str) -> str:
    """Build a safe read-test command for the given path."""
    safe = shlex.quote(path)
    return f"timeout 5 ls {safe} >/dev/null 2>&1 && echo ok || echo fail"


def _cmd_writecheck(path: str) -> str:
    """Build a safe write-test command for the given path."""
    probe = shlex.quote(path + "/.mcp_probe")
    return f"timeout 5 touch {probe} 2>/dev/null && rm -f {probe} && echo ok || echo fail"


# ── Internal helpers ─────────────────────────────────────────────────────────

def _ssh_exec(host: str, port: int, user: str, command: str) -> tuple[str, str, int]:
    """
    Execute a command on a remote host via SSH.

    Args:
        host: Remote hostname or IP.
        port: SSH port number.
        user: SSH username.
        command: Shell command string to execute on the remote host.

    Returns:
        Tuple of (stdout, stderr, exit_code).

    Raises:
        RuntimeError: If paramiko is not installed.
        Exception: On SSH connection or execution failure.
    """
    try:
        import paramiko
    except ImportError as exc:
        raise RuntimeError("paramiko is not installed: pip install paramiko") from exc

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        kwargs: dict[str, Any] = {
            "hostname": host,
            "port": port,
            "username": user,
            "timeout": _SSH_TIMEOUT,
            "banner_timeout": _SSH_TIMEOUT,
            "auth_timeout": _SSH_TIMEOUT,
        }
        if _SSH_KEY_PATH and os.path.exists(_SSH_KEY_PATH):
            kwargs["key_filename"] = _SSH_KEY_PATH
        elif _SSH_PASSWORD:
            kwargs["password"] = _SSH_PASSWORD
            kwargs["look_for_keys"] = False
        else:
            kwargs["look_for_keys"] = True

        client.connect(**kwargs)
        _stdin, out, err = client.exec_command(command, timeout=_SSH_TIMEOUT)
        code = out.channel.recv_exit_status()
        return (
            out.read().decode("utf-8", errors="replace").strip(),
            err.read().decode("utf-8", errors="replace").strip(),
            code,
        )
    finally:
        client.close()


def _check_port(host: str, port: int = 22) -> bool:
    """Return True if TCP port is reachable within timeout."""
    try:
        with socket.create_connection((host, port), timeout=_SSH_TIMEOUT):
            return True
    except OSError:
        return False


def _error(msg: str, exc: Exception | None = None) -> dict[str, Any]:
    """Standardised error response dict."""
    if exc:
        logger.error("%s: %s", msg, exc)
    return {"error": True, "message": msg, "detail": str(exc) if exc else None}


# ── Public tool functions ────────────────────────────────────────────────────

def get_agent_status() -> dict[str, Any]:
    """
    Check if the OpenClaw agent process is running on each agent VM.

    Connects to nova (10.1.20.21), mira (10.1.20.22), orin (10.1.20.23)
    via SSH and checks the openclaw systemd service and process count.

    Returns:
        dict with 'agents' list. Each entry has: agent, host, ssh_reachable,
        process_running, service_status, process_count, recent_log, error.
        Top-level keys: all_running, healthy, ssh_user.
    """
    agents: list[dict[str, Any]] = []

    for agent_name, host in _AGENT_HOSTS.items():
        entry: dict[str, Any] = {
            "agent": agent_name,
            "host": host,
            "ssh_reachable": False,
            "process_running": False,
            "service_status": "unknown",
            "error": None,
        }

        if not _check_port(host, _SSH_PORT):
            entry["error"] = "SSH port not reachable"
            agents.append(entry)
            continue

        entry["ssh_reachable"] = True
        try:
            svc_out, _, _ = _ssh_exec(host, _SSH_PORT, _SSH_USER, _CMD_SVC)
            entry["service_status"] = svc_out.strip() or "unknown"

            proc_out, _, _ = _ssh_exec(host, _SSH_PORT, _SSH_USER, _CMD_PROC)
            count = int(proc_out.strip() or "0")
            entry["process_running"] = count > 0 or entry["service_status"] == "active"
            entry["process_count"] = count

            log_out, _, _ = _ssh_exec(host, _SSH_PORT, _SSH_USER, _CMD_LOG5)
            entry["recent_log"] = log_out or "(no logs found)"
        except Exception as exc:
            entry["error"] = str(exc)
            logger.warning("SSH check failed for %s (%s): %s", agent_name, host, exc)

        agents.append(entry)

    all_running = all(
        a.get("process_running") or a.get("service_status") == "active"
        for a in agents
    )
    return {
        "agents": agents,
        "all_running": all_running,
        "healthy": all_running,
        "ssh_user": _SSH_USER,
    }


def get_agent_logs(agent: str) -> dict[str, Any]:
    """
    Retrieve recent OpenClaw logs from a specific agent VM.

    Args:
        agent: Agent name — one of 'nova', 'mira', 'orin'.

    Returns:
        dict with 'logs' (last 50 lines), 'agent', 'host', 'stderr', 'exit_code'.
    """
    host = _AGENT_HOSTS.get(agent.lower())
    if not host:
        return _error(f"Unknown agent '{agent}'. Valid: {list(_AGENT_HOSTS)}")
    if not _check_port(host, _SSH_PORT):
        return _error(f"SSH port not reachable on {host} ({agent})")
    try:
        out, err, code = _ssh_exec(host, _SSH_PORT, _SSH_USER, _CMD_LOG50)
        return {
            "agent": agent,
            "host": host,
            "logs": out or "(empty)",
            "stderr": err or None,
            "exit_code": code,
        }
    except Exception as exc:
        return _error(f"Failed to get logs from agent '{agent}' ({host})", exc)


def check_nfs_mounts() -> dict[str, Any]:
    """
    Verify NFS mounts on Nova are healthy.

    Checks /mnt/openclaw and /mnt/openclaw-shared against NFS server 10.1.40.11.
    Tests for: is it mounted, can we read it, can we write to it, is it stale.
    This is the recurring watchdog check that has historically failed silently.

    Returns:
        dict with 'mounts' list. Each entry has: path, label, nfs_server,
        mounted, read_ok, write_ok, stale, mount_info, error.
        Top-level: all_healthy, nova_host, nfs_server.
    """
    if not _check_port(_NFS_NOVA_HOST, _SSH_PORT):
        return _error(f"Cannot reach Nova at {_NFS_NOVA_HOST} port {_SSH_PORT}")

    paths = [
        (_NFS_MOUNT_OPENCLAW, "openclaw"),
        (_NFS_MOUNT_SHARED, "openclaw-shared"),
    ]
    results: list[dict[str, Any]] = []

    for path, label in paths:
        entry: dict[str, Any] = {
            "path": path,
            "label": label,
            "nfs_server": _NFS_SERVER,
            "mounted": False,
            "read_ok": False,
            "write_ok": False,
            "stale": False,
            "error": None,
        }
        try:
            mout, _, _ = _ssh_exec(_NFS_NOVA_HOST, _SSH_PORT, _SSH_USER, _cmd_mountcheck(path))
            entry["mounted"] = bool(mout.strip())
            entry["mount_info"] = mout.strip()

            if entry["mounted"]:
                rout, _, _ = _ssh_exec(_NFS_NOVA_HOST, _SSH_PORT, _SSH_USER, _cmd_readcheck(path))
                entry["read_ok"] = "ok" in rout

                wout, _, _ = _ssh_exec(_NFS_NOVA_HOST, _SSH_PORT, _SSH_USER, _cmd_writecheck(path))
                entry["write_ok"] = "ok" in wout

                if not entry["read_ok"]:
                    entry["stale"] = True
                    entry["error"] = "Stale NFS handle — ls timed out on mounted path"
        except Exception as exc:
            entry["error"] = str(exc)
            logger.warning("NFS check failed for %s: %s", path, exc)

        results.append(entry)

    all_healthy = all(r["mounted"] and r["read_ok"] and not r["stale"] for r in results)
    return {
        "mounts": results,
        "all_healthy": all_healthy,
        "nova_host": _NFS_NOVA_HOST,
        "nfs_server": _NFS_SERVER,
    }
