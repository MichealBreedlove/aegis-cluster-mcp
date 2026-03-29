"""
Unit tests for aegis-cluster-mcp tools.

All external API calls are mocked -- no live cluster required.
Run with: pytest tests/
"""

from __future__ import annotations

import pytest
from unittest.mock import MagicMock, patch


# ── Proxmox tests ─────────────────────────────────────────────────────────────

class TestProxmox:
    """Tests for proxmox module with mocked ProxmoxAPI."""

    def _make_px(self):
        px = MagicMock()
        px.nodes.get.return_value = [{"node": "pve"}]
        px.nodes.return_value.status.get.return_value = {
            "cpu": 0.15, "cpuinfo": {"cpus": 32},
            "memory": {"used": 16 * 1024**3, "total": 64 * 1024**3},
            "rootfs": {"used": 50 * 1024**3, "total": 500 * 1024**3},
            "uptime": 86400 * 3, "pveversion": "8.1.0", "kversion": "6.5.11",
        }
        return px

    def test_node_status_success(self):
        from aegis_mcp import proxmox
        with patch.object(proxmox, "_get_client", return_value=self._make_px()):
            r = proxmox.get_node_status("nova")
        assert r["status"] == "online"
        assert r["cpu"] == 0.15
        assert r["uptime_days"] == 3.0
        assert "error" not in r

    def test_node_status_connection_error(self):
        from aegis_mcp import proxmox
        with patch.object(proxmox, "_get_client", side_effect=Exception("refused")):
            r = proxmox.get_node_status("nova")
        assert r["error"] is True
        assert "refused" in r["detail"]

    def test_cluster_health_all_online(self):
        from aegis_mcp import proxmox
        with patch.object(proxmox, "_get_client", return_value=self._make_px()):
            r = proxmox.get_cluster_health()
        assert r["healthy"] is True
        assert set(r["nodes"]) == {"nova", "mira", "orin"}

    def test_cluster_health_one_node_down(self):
        from aegis_mcp import proxmox
        def fail_orin(node: str):
            if node == "orin":
                raise Exception("unreachable")
            return self._make_px()
        with patch.object(proxmox, "_get_client", side_effect=fail_orin):
            r = proxmox.get_cluster_health()
        assert r["healthy"] is False
        assert r["nodes"]["orin"]["error"] is True

    def test_list_vms_both_types(self):
        from aegis_mcp import proxmox
        px = self._make_px()
        px.nodes.return_value.qemu.get.return_value = [
            {"vmid": 100, "name": "ubuntu-vm", "status": "running",
             "cpu": 0.1, "mem": 2*1024**3, "disk": 20*1024**3, "uptime": 3600},
        ]
        px.nodes.return_value.lxc.get.return_value = [
            {"vmid": 200, "name": "truenas", "status": "running",
             "cpu": 0.05, "mem": 8*1024**3, "disk": 100*1024**3, "uptime": 7200},
        ]
        with patch.object(proxmox, "_get_client", return_value=px):
            r = proxmox.list_vms("nova")
        assert r["count"] == 2
        assert {v["type"] for v in r["vms"]} == {"qemu", "lxc"}

    def test_restart_requires_confirm(self):
        from aegis_mcp import proxmox
        r = proxmox.restart_vm("nova", 100, confirm=False)
        assert r["error"] is True
        assert r["confirmed"] is False
        assert "confirm=True" in r["message"]

    def test_restart_no_api_without_confirm(self):
        from aegis_mcp import proxmox
        with patch.object(proxmox, "_get_client") as mock_client:
            proxmox.restart_vm("nova", 100, confirm=False)
            mock_client.assert_not_called()

    def test_restart_with_confirm_succeeds(self):
        from aegis_mcp import proxmox
        px = self._make_px()
        px.nodes.return_value.qemu.return_value.status.current.get.return_value = {}
        px.nodes.return_value.qemu.return_value.status.reboot.post.return_value = "UPID:pve:task1"
        with patch.object(proxmox, "_get_client", return_value=px):
            r = proxmox.restart_vm("nova", 100, confirm=True)
        assert r["success"] is True
        assert r["vmid"] == 100
        assert r["action"] == "restart"


# ── TrueNAS tests ─────────────────────────────────────────────────────────────

class TestTrueNAS:
    """Tests for truenas module with mocked HTTP responses."""

    def _pool_data(self):
        return [{
            "name": "Tank", "id": 1, "status": "ONLINE", "healthy": True,
            "size": 12 * 1024**4, "allocated": 4 * 1024**4, "free": 8 * 1024**4,
            "fragmentation": "3%", "autotrim": {"parsed": "on"},
            "scan": {"state": "FINISHED", "end_time": {"$date": 0}, "errors": 0},
        }]

    def test_pools_healthy(self):
        from aegis_mcp import truenas
        with patch.object(truenas, "_get", return_value=self._pool_data()):
            r = truenas.get_zfs_pools()
        assert r["all_healthy"] is True
        assert r["pools"][0]["name"] == "Tank"
        assert r["pools"][0]["status"] == "ONLINE"
        assert r["pool_count"] == 1

    def test_pools_connection_failure(self):
        from aegis_mcp import truenas
        with patch.object(truenas, "_get", side_effect=Exception("timeout")):
            r = truenas.get_zfs_pools()
        assert r["error"] is True

    def test_no_alerts_is_healthy(self):
        from aegis_mcp import truenas
        with patch.object(truenas, "_get", return_value=[]):
            r = truenas.get_truenas_alerts()
        assert r["healthy"] is True
        assert r["critical_count"] == 0
        assert r["warning_count"] == 0

    def test_critical_alert_unhealthy(self):
        from aegis_mcp import truenas
        alerts = [{"id": "1", "level": "CRITICAL", "formatted": "Pool Tank degraded",
                   "source": "ZFS", "datetime": {"$date": 0}, "dismissed": False,
                   "one_shot": False}]
        with patch.object(truenas, "_get", return_value=alerts):
            r = truenas.get_truenas_alerts()
        assert r["healthy"] is False
        assert r["critical_count"] == 1


# ── OPNsense tests ─────────────────────────────────────────────────────────────

class TestOPNsense:
    """Tests for opnsense module with mocked HTTP responses."""

    def test_status_partial_success(self):
        from aegis_mcp import opnsense
        def selective(path: str):
            if "firmware" in path:
                return {"product_version": "24.1", "product_name": "OPNsense"}
            raise Exception("endpoint unavailable")
        with patch.object(opnsense, "_get", side_effect=selective):
            r = opnsense.get_opnsense_status()
        assert r["firmware_version"] == "24.1"
        assert "interfaces" in r  # graceful degradation

    def test_dns_entries_success(self):
        from aegis_mcp import opnsense
        rows = [{"host": "nova", "domain": "aegis.local", "ip": "10.1.1.2",
                 "description": "Proxmox Nova", "enabled": "1"}]
        with patch.object(opnsense, "_get", return_value={"rows": rows}):
            r = opnsense.get_dns_entries()
        assert r["count"] == 1
        assert r["entries"][0]["hostname"] == "nova"
        assert r["entries"][0]["enabled"] is True

    def test_dns_entries_auth_failure(self):
        from aegis_mcp import opnsense
        with patch.object(opnsense, "_get", side_effect=Exception("401 Unauthorized")):
            r = opnsense.get_dns_entries()
        assert r["error"] is True


# ── Prometheus tests ───────────────────────────────────────────────────────────

class TestPrometheus:
    """Tests for prometheus module with mocked HTTP responses."""

    def test_no_firing_alerts(self):
        from aegis_mcp import prometheus
        resp = {"status": "success", "data": {"alerts": [
            {"state": "inactive",
             "labels": {"alertname": "HighCPU", "severity": "warning"},
             "annotations": {}, "activeAt": ""},
        ]}}
        with patch.object(prometheus, "_prom_get", return_value=resp):
            r = prometheus.get_prometheus_alerts()
        assert r["healthy"] is True
        assert r["firing_count"] == 0
        assert r["inactive_count"] == 1

    def test_firing_alert(self):
        from aegis_mcp import prometheus
        resp = {"status": "success", "data": {"alerts": [
            {"state": "firing",
             "labels": {"alertname": "NodeDown", "severity": "critical", "instance": "10.1.1.4:9100"},
             "annotations": {"summary": "Mira is down", "description": ""},
             "activeAt": "2024-01-01T00:00:00Z"},
        ]}}
        with patch.object(prometheus, "_prom_get", return_value=resp):
            r = prometheus.get_prometheus_alerts()
        assert r["healthy"] is False
        assert r["firing_count"] == 1
        assert r["firing"][0]["name"] == "NodeDown"

    def test_connection_error(self):
        from aegis_mcp import prometheus
        with patch.object(prometheus, "_prom_get", side_effect=Exception("refused")):
            r = prometheus.get_prometheus_alerts()
        assert r["error"] is True


# ── Wazuh tests ───────────────────────────────────────────────────────────────

class TestWazuh:
    """Tests for wazuh module with mocked HTTP responses."""

    def test_agents_with_disconnected(self):
        from aegis_mcp import wazuh
        data = {"data": {"affected_items": [
            {"id": "001", "name": "nova-agent", "ip": "10.1.20.21",
             "status": "active", "os": {"name": "Ubuntu", "version": "22.04"},
             "version": "4.7.0", "lastKeepAlive": "2024-01-01T12:00:00Z",
             "node_name": "master", "group": ["default"]},
            {"id": "002", "name": "mira-agent", "ip": "10.1.20.22",
             "status": "disconnected", "os": {}, "version": "4.7.0",
             "lastKeepAlive": "", "node_name": "master", "group": []},
        ]}}
        with patch.object(wazuh, "_get", return_value=data):
            r = wazuh.get_wazuh_agents()
        assert r["total"] == 2
        assert r["active_count"] == 1
        assert r["disconnected_count"] == 1
        assert r["healthy"] is False

    def test_hours_clamped_to_max(self):
        from aegis_mcp import wazuh
        with patch.object(wazuh, "_get", return_value={"data": {"affected_items": []}}):
            r = wazuh.get_recent_alerts(hours=9999)
        assert r["hours"] == 168

    def test_severity_buckets(self):
        from aegis_mcp import wazuh
        data = {"data": {"affected_items": [
            {"timestamp": "2024-01-01T12:00:00Z",
             "agent": {"id": "001", "name": "nova", "ip": "10.1.20.21"},
             "rule": {"id": "5710", "description": "SSH brute force",
                      "level": 10, "groups": ["syslog"]},
             "location": "/var/log/auth.log", "full_log": "Failed password"},
            {"timestamp": "2024-01-01T11:00:00Z",
             "agent": {"id": "001", "name": "nova", "ip": "10.1.20.21"},
             "rule": {"id": "1001", "description": "Low priority",
                      "level": 2, "groups": []},
             "location": "syslog", "full_log": ""},
        ]}}
        with patch.object(wazuh, "_get", return_value=data):
            r = wazuh.get_recent_alerts(hours=24)
        assert r["total"] == 2
        assert r["high_count"] == 1
        assert r["low_count"] == 1
        assert r["has_critical"] is False

    def test_wazuh_api_error(self):
        from aegis_mcp import wazuh
        with patch.object(wazuh, "_get", side_effect=Exception("auth failed")):
            r = wazuh.get_wazuh_agents()
        assert r["error"] is True


# ── SSH health tests ──────────────────────────────────────────────────────────

class TestSSHHealth:
    """Tests for ssh_health module with mocked SSH and socket calls."""

    def test_agents_all_unreachable(self):
        from aegis_mcp import ssh_health
        with patch.object(ssh_health, "_check_port", return_value=False):
            r = ssh_health.get_agent_status()
        assert r["healthy"] is False
        assert len(r["agents"]) == 3
        assert all(not a["ssh_reachable"] for a in r["agents"])

    def test_agents_all_running(self):
        from aegis_mcp import ssh_health

        def mock_ssh(host, port, user, cmd):
            if "systemctl" in cmd:
                return ("active", "", 0)
            if "pgrep" in cmd:
                return ("2", "", 0)
            return ("log line 1", "", 0)

        with patch.object(ssh_health, "_check_port", return_value=True), \
             patch.object(ssh_health, "_ssh_exec", side_effect=mock_ssh):
            r = ssh_health.get_agent_status()

        assert r["healthy"] is True
        assert all(a["process_running"] for a in r["agents"])

    def test_agent_logs_unknown_node(self):
        from aegis_mcp import ssh_health
        r = ssh_health.get_agent_logs("invalid-node")
        assert r["error"] is True
        assert "Unknown agent" in r["message"]

    def test_nfs_nova_unreachable(self):
        from aegis_mcp import ssh_health
        with patch.object(ssh_health, "_check_port", return_value=False):
            r = ssh_health.check_nfs_mounts()
        assert r["error"] is True

    def test_nfs_all_healthy(self):
        from aegis_mcp import ssh_health

        def mock_ssh(host, port, user, cmd):
            if "findmnt" in cmd:
                return ("nfs 10.1.40.11:/openclaw", "", 0)
            return ("ok", "", 0)

        with patch.object(ssh_health, "_check_port", return_value=True), \
             patch.object(ssh_health, "_ssh_exec", side_effect=mock_ssh):
            r = ssh_health.check_nfs_mounts()

        assert r["all_healthy"] is True
        assert all(m["mounted"] and m["read_ok"] for m in r["mounts"])

    def test_nfs_stale_handle_detected(self):
        from aegis_mcp import ssh_health

        def mock_ssh(host, port, user, cmd):
            if "findmnt" in cmd:
                return ("nfs 10.1.40.11:/openclaw", "", 0)
            return ("fail", "", 1)  # ls fails = stale

        with patch.object(ssh_health, "_check_port", return_value=True), \
             patch.object(ssh_health, "_ssh_exec", side_effect=mock_ssh):
            r = ssh_health.check_nfs_mounts()

        assert r["all_healthy"] is False
        assert all(m["stale"] for m in r["mounts"])


# ── Server dispatch tests ──────────────────────────────────────────────────────

class TestServerDispatch:
    """Smoke tests for MCP server tool registration and dispatch."""

    @pytest.mark.asyncio
    async def test_list_tools_count(self):
        from aegis_mcp.server import list_tools
        tools = await list_tools()
        assert len(tools) >= 18
        names = {t.name for t in tools}
        assert "get_cluster_health" in names
        assert "restart_vm" in names
        assert "check_nfs_mounts" in names
        assert "get_recent_alerts" in names

    @pytest.mark.asyncio
    async def test_unknown_tool_returns_error(self):
        from aegis_mcp.server import call_tool
        import json
        r = await call_tool("nonexistent_tool", {})
        d = json.loads(r[0].text)
        assert d["error"] is True
        assert "Unknown tool" in d["message"]

    @pytest.mark.asyncio
    async def test_restart_without_confirm_is_safe(self):
        from aegis_mcp.server import call_tool
        import json
        r = await call_tool("restart_vm", {"node": "nova", "vmid": 100})
        d = json.loads(r[0].text)
        assert d["error"] is True
        assert d["confirmed"] is False
