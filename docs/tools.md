# Aegis Cluster MCP — Tool Reference

Every tool returns a JSON object. On failure, the response always contains
`"error": true` and a `"message"` string — tools never raise exceptions to
the caller.

---

## Cluster Health

### `get_cluster_health()`

Returns a health snapshot for all three Proxmox nodes simultaneously.

```json
{
  "healthy": true,
  "nodes": {
    "nova": { "status": "online", "cpu": 0.12, "mem_percent": 28.4, "uptime_days": 14.2, ... },
    "mira": { "status": "online", "cpu": 0.05, "mem_percent": 15.1, "uptime_days": 14.2, ... },
    "orin": { "status": "online", "cpu": 0.08, "mem_percent": 22.0, "uptime_days": 14.2, ... }
  }
}
```

---

### `get_node_status(node: str)`

Detailed status for a single node. `node` must be one of `nova`, `mira`, `orin`.

```json
{
  "node": "nova",
  "pve_node": "pve1",
  "status": "online",
  "cpu": 0.12,
  "cpu_count": 32,
  "mem_used_gb": 18.4,
  "mem_total_gb": 64.0,
  "mem_percent": 28.8,
  "disk_used_gb": 52.1,
  "disk_total_gb": 500.0,
  "uptime_seconds": 1228800,
  "uptime_days": 14.2,
  "pve_version": "8.1.0",
  "kernel": "6.5.11"
}
```

---

### `get_proxmox_alerts()`

Scans all three nodes for VMs/CTs in unexpected states (anything other than `running` or `stopped`).

```json
{
  "alerts": [
    {
      "node": "mira",
      "vmid": 105,
      "name": "worker-vm",
      "type": "qemu",
      "status": "paused",
      "severity": "warning"
    }
  ],
  "alert_count": 1,
  "node_errors": [],
  "healthy": false
}
```

---

## VM / Container Management

### `list_vms(node: str)`

Lists all VMs and containers on a node. Returns both QEMU VMs (`type: qemu`) and
LXC containers (`type: lxc`).

```json
{
  "node": "nova",
  "count": 12,
  "vms": [
    {
      "vmid": 100,
      "name": "ubuntu-worker",
      "type": "qemu",
      "status": "running",
      "cpu": 0.04,
      "mem_mb": 4096.0,
      "disk_gb": 50.0,
      "uptime_seconds": 86400
    },
    {
      "vmid": 200,
      "name": "truenas",
      "type": "lxc",
      "status": "running",
      "cpu": 0.01,
      "mem_mb": 8192.0,
      "disk_gb": 200.0,
      "uptime_seconds": 86400
    }
  ]
}
```

---

### `get_vm_status(node: str, vmid: int)`

Detailed runtime status including network and disk I/O counters.

```json
{
  "node": "nova",
  "vmid": 100,
  "type": "qemu",
  "name": "ubuntu-worker",
  "status": "running",
  "cpu": 0.04,
  "cpus": 4,
  "mem_used_mb": 2048.0,
  "mem_total_mb": 4096.0,
  "mem_percent": 50.0,
  "disk_read_mb": 1024.5,
  "disk_write_mb": 512.3,
  "net_in_mb": 256.1,
  "net_out_mb": 128.4,
  "uptime_seconds": 86400,
  "uptime_days": 1.0,
  "ha_state": "none"
}
```

---

### `restart_vm(node: str, vmid: int, confirm: bool)`

**Destructive operation.** You must pass `confirm: true` to proceed. Without it:

```json
{
  "error": true,
  "message": "Restart of VM 100 on nova requires confirm=True. Re-call with confirm=True to proceed.",
  "confirmed": false,
  "action": "restart"
}
```

With `confirm: true`:

```json
{
  "success": true,
  "node": "nova",
  "vmid": 100,
  "type": "qemu",
  "task_id": "UPID:pve1:00001234:00000001:reboot:",
  "action": "restart",
  "message": "Restart task queued for VM 100 on nova"
}
```

---

### `get_vm_logs(node: str, vmid: int)`

Recent Proxmox task log entries for a VM (last 20 tasks).

```json
{
  "node": "nova",
  "vmid": 100,
  "count": 3,
  "tasks": [
    {
      "upid": "UPID:pve1:00001234:reboot:",
      "type": "qmreboot",
      "status": "OK",
      "starttime": 1700000000,
      "endtime": 1700000030,
      "user": "root@pam"
    }
  ]
}
```

---

## Storage / ZFS

### `get_zfs_pools()`

Status and space usage for all ZFS pools on TrueNAS (Tank, Backup, Archive).

```json
{
  "pool_count": 3,
  "all_healthy": true,
  "truenas_host": "10.1.1.11",
  "pools": [
    {
      "name": "Tank",
      "status": "ONLINE",
      "healthy": true,
      "size_gb": 12288.0,
      "allocated_gb": 4096.0,
      "free_gb": 8192.0,
      "used_percent": 33.3,
      "fragmentation": "3%",
      "autotrim": "on",
      "scan": { "state": "FINISHED", "errors": 0 }
    }
  ]
}
```

---

### `get_zfs_datasets()`

All ZFS datasets with used/available space.

```json
{
  "count": 24,
  "datasets": [
    {
      "name": "Tank/media",
      "pool": "Tank",
      "type": "FILESYSTEM",
      "used_gb": 1024.5,
      "available_gb": 7167.5,
      "referenced_gb": 512.2,
      "mountpoint": "/mnt/Tank/media",
      "compression": "lz4",
      "encrypted": false,
      "children_count": 3
    }
  ]
}
```

---

### `get_truenas_alerts()`

Active TrueNAS alerts and warnings.

```json
{
  "total_count": 1,
  "critical_count": 0,
  "warning_count": 1,
  "healthy": true,
  "alerts": [
    {
      "id": "abc123",
      "level": "WARNING",
      "message": "Pool Tank is 85% full",
      "source": "ZFS",
      "dismissed": false
    }
  ]
}
```

---

### `check_nfs_mounts()`

Verifies `/mnt/openclaw` and `/mnt/openclaw-shared` on Nova are mounted and
accessible. Tests actual read and write I/O to catch stale NFS handles.

```json
{
  "all_healthy": true,
  "nova_host": "10.1.1.2",
  "nfs_server": "10.1.40.11",
  "mounts": [
    {
      "path": "/mnt/openclaw",
      "label": "openclaw",
      "nfs_server": "10.1.40.11",
      "mounted": true,
      "read_ok": true,
      "write_ok": true,
      "stale": false,
      "mount_info": "nfs 10.1.40.11:/openclaw",
      "error": null
    },
    {
      "path": "/mnt/openclaw-shared",
      "label": "openclaw-shared",
      "nfs_server": "10.1.40.11",
      "mounted": true,
      "read_ok": true,
      "write_ok": true,
      "stale": false,
      "mount_info": "nfs 10.1.40.11:/openclaw-shared",
      "error": null
    }
  ]
}
```

Stale NFS handle detected:
```json
{
  "all_healthy": false,
  "mounts": [
    {
      "path": "/mnt/openclaw",
      "mounted": true,
      "read_ok": false,
      "stale": true,
      "error": "Stale NFS handle — ls timed out on mounted path"
    }
  ]
}
```

---

## OpenClaw Agent Health

### `get_agent_status()`

Checks the OpenClaw agent process on all three agent VMs via SSH.

```json
{
  "healthy": true,
  "all_running": true,
  "ssh_user": "openclaw",
  "agents": [
    {
      "agent": "nova",
      "host": "10.1.20.21",
      "ssh_reachable": true,
      "process_running": true,
      "service_status": "active",
      "process_count": 2,
      "recent_log": "Jan 01 12:00:00 nova openclaw[1234]: Heartbeat OK",
      "error": null
    }
  ]
}
```

---

### `get_agent_logs(agent: str)`

Recent OpenClaw logs from a specific agent VM (`nova`, `mira`, or `orin`).

```json
{
  "agent": "nova",
  "host": "10.1.20.21",
  "logs": "Jan 01 12:00:00 nova openclaw[1234]: Heartbeat OK\nJan 01 12:00:10 ...",
  "stderr": null,
  "exit_code": 0
}
```

---

## Network

### `get_opnsense_status()`

Overall OPNsense firewall health.

```json
{
  "host": "10.1.1.1",
  "hostname": "OPNsense",
  "firmware_version": "24.1",
  "product_name": "OPNsense",
  "cpu_usage": "5%",
  "mem_used_percent": 22,
  "uptime": "14 days",
  "interface_count": 5,
  "interfaces": [
    {
      "name": "igc0",
      "description": "WAN",
      "bytes_in": 10240000,
      "bytes_out": 5120000,
      "errors_in": 0,
      "errors_out": 0
    }
  ],
  "gateways": [
    {
      "name": "WAN_DHCP",
      "address": "192.168.1.1",
      "status": "online",
      "loss": "0%",
      "delay": "2.3ms"
    }
  ]
}
```

---

### `get_dns_entries()`

Custom DNS host overrides from OPNsense Unbound.

```json
{
  "count": 12,
  "entries": [
    {
      "hostname": "nova",
      "domain": "aegis.local",
      "ip_address": "10.1.1.2",
      "description": "Proxmox Nova hypervisor",
      "enabled": true
    }
  ]
}
```

---

### `get_prometheus_alerts()`

Currently firing Prometheus alert rules.

```json
{
  "firing_count": 1,
  "pending_count": 0,
  "inactive_count": 42,
  "healthy": false,
  "prometheus_host": "10.1.70.25:9090",
  "firing": [
    {
      "name": "NodeDown",
      "state": "firing",
      "severity": "critical",
      "instance": "10.1.1.4:9100",
      "job": "node-exporter",
      "summary": "Node mira is not reachable",
      "active_at": "2024-01-01T12:00:00Z"
    }
  ],
  "pending": []
}
```

---

### `get_prometheus_targets()`

Health of all Prometheus scrape targets.

```json
{
  "up_count": 15,
  "down_count": 0,
  "healthy": true,
  "up": [
    {
      "job": "node-exporter",
      "instance": "10.1.1.2:9100",
      "health": "up",
      "last_scrape": "2024-01-01T12:00:05Z",
      "last_error": "",
      "scrape_duration_ms": 12.4
    }
  ],
  "down": []
}
```

---

## Security

### `get_wazuh_agents()`

All Wazuh agents and their connection health.

```json
{
  "total": 8,
  "active_count": 7,
  "disconnected_count": 1,
  "never_connected_count": 0,
  "healthy": false,
  "agents": [
    {
      "id": "001",
      "name": "nova-agent",
      "ip": "10.1.20.21",
      "status": "active",
      "os_name": "Ubuntu 22.04",
      "os_platform": "ubuntu",
      "version": "4.7.0",
      "last_keepalive": "2024-01-01T12:00:00Z",
      "node_name": "master",
      "group": ["default"]
    }
  ]
}
```

---

### `get_recent_alerts(hours: int = 24)`

Recent Wazuh security alerts. `hours` is clamped to 1–168 (1 hour to 1 week).

```json
{
  "total": 42,
  "hours": 24,
  "has_critical": false,
  "critical_count": 0,
  "high_count": 3,
  "medium_count": 15,
  "low_count": 24,
  "alerts": [
    {
      "timestamp": "2024-01-01T12:00:00Z",
      "agent_id": "001",
      "agent_name": "nova-agent",
      "agent_ip": "10.1.20.21",
      "rule_id": "5710",
      "rule_description": "SSH brute force attempt",
      "rule_level": 10,
      "rule_groups": ["syslog", "attacks"],
      "location": "/var/log/auth.log",
      "full_log": "Failed password for root from 1.2.3.4 port 54321"
    }
  ]
}
```

---

## Error Response Format

All tools return a consistent error dict on failure — they never raise exceptions:

```json
{
  "error": true,
  "message": "Human-readable description of what went wrong",
  "detail": "Original exception message or null"
}
```
