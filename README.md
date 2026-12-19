# aegis-cluster-mcp

An MCP (Model Context Protocol) server that gives Claude native tool access to every layer of the Aegis homelab cluster — Proxmox hypervisors, TrueNAS storage, OPNsense firewall, Prometheus alerting, Wazuh SIEM, and OpenClaw agent VMs.

Built by Micheal Breedlove as both a production operations tool and a cybersecurity/infrastructure engineering portfolio piece.

---

## What this is

Instead of copy-pasting API outputs into Claude, this server lets Claude **directly query and act on your infrastructure** as native MCP tools. You ask a question in plain English; Claude calls the right tool, parses the response, and gives you an answer grounded in live cluster state.

**20 tools across 6 subsystems:**

| Subsystem | Tools |
|---|---|
| Proxmox (Nova/Mira/Orin) | `get_cluster_health`, `get_node_status`, `get_proxmox_alerts`, `list_vms`, `get_vm_status`, `restart_vm`, `get_vm_logs` |
| TrueNAS SCALE | `get_zfs_pools`, `get_zfs_datasets`, `get_truenas_alerts` |
| NFS / SSH | `check_nfs_mounts`, `get_agent_status`, `get_agent_logs` |
| OPNsense | `get_opnsense_status`, `get_dns_entries` |
| Prometheus | `get_prometheus_alerts`, `get_prometheus_targets` |
| Wazuh | `get_wazuh_agents`, `get_recent_alerts` |

---

## Quick Start

### 1. Clone and install

```bash
git clone https://github.com/MichealBreedlove/aegis-cluster-mcp.git
cd aegis-cluster-mcp
pip install -e .
```

### 2. Configure credentials

```bash
cp config/.env.example config/.env
# Edit config/.env with your actual credentials
```

### 3. Register with Claude Code

```bash
claude mcp add aegis-cluster --command aegis-mcp
```

Or add to your `~/.claude/mcp_servers.json` manually:

```json
{
  "aegis-cluster": {
    "command": "aegis-mcp",
    "env": {
      "PROXMOX_TOKEN_SECRET": "your-secret-here",
      "TRUENAS_API_KEY": "your-key-here"
    }
  }
}
```

### 4. Verify it works

In Claude Code:
```
Use get_cluster_health to check the status of all three Proxmox nodes.
```

---

## Environment Variable Reference

All credentials are read from environment variables. Never hardcode secrets.

### Proxmox

| Variable | Default | Description |
|---|---|---|
| `PROXMOX_NOVA_HOST` | `10.1.1.2` | Nova (PROXMOX-1) hostname/IP |
| `PROXMOX_MIRA_HOST` | `10.1.1.4` | Mira (PROXMOX-2) hostname/IP |
| `PROXMOX_ORIN_HOST` | `10.1.1.5` | Orin (PROXMOX-3) hostname/IP |
| `PROXMOX_PORT` | `8006` | Proxmox API port |
| `PROXMOX_TOKEN_ID` | — | API token in `user@realm!tokenid` format |
| `PROXMOX_TOKEN_SECRET` | — | API token secret value |
| `PROXMOX_VERIFY_SSL` | `false` | Verify TLS certificate |

To create an API token in Proxmox: Datacenter → API Tokens → Add.
Minimum required permissions: `VM.Audit`, `Datastore.Audit`, `Sys.Audit`.

### TrueNAS

| Variable | Default | Description |
|---|---|---|
| `TRUENAS_HOST` | `10.1.1.11` | TrueNAS hostname/IP |
| `TRUENAS_API_KEY` | — | TrueNAS API key (Credentials → API Keys) |
| `TRUENAS_VERIFY_SSL` | `false` | Verify TLS certificate |

### OPNsense

| Variable | Default | Description |
|---|---|---|
| `OPNSENSE_HOST` | `10.1.1.1` | OPNsense hostname/IP |
| `OPNSENSE_API_KEY` | — | API key (System → Access → Users → Edit → API Keys) |
| `OPNSENSE_API_SECRET` | — | API secret |
| `OPNSENSE_VERIFY_SSL` | `false` | Verify TLS certificate |

### Prometheus / Grafana

| Variable | Default | Description |
|---|---|---|
| `PROMETHEUS_HOST` | `10.1.70.25` | Prometheus hostname/IP |
| `PROMETHEUS_PORT` | `9090` | Prometheus port |
| `GRAFANA_HOST` | `10.1.70.25` | Grafana hostname/IP |
| `GRAFANA_PORT` | `3000` | Grafana port |
| `PROMETHEUS_USER` | _(empty)_ | Optional basic auth user |
| `PROMETHEUS_PASSWORD` | _(empty)_ | Optional basic auth password |

### Wazuh

| Variable | Default | Description |
|---|---|---|
| `WAZUH_HOST` | `10.1.1.26` | Wazuh manager hostname/IP |
| `WAZUH_PORT` | `55000` | Wazuh API port |
| `WAZUH_USER` | `wazuh` | API username |
| `WAZUH_PASSWORD` | — | API password |
| `WAZUH_VERIFY_SSL` | `false` | Verify TLS certificate |

### OpenClaw Agent VMs

| Variable | Default | Description |
|---|---|---|
| `AGENT_NOVA_HOST` | `10.1.20.21` | Nova agent VM IP |
| `AGENT_MIRA_HOST` | `10.1.20.22` | Mira agent VM IP |
| `AGENT_ORIN_HOST` | `10.1.20.23` | Orin agent VM IP |
| `AGENT_SSH_USER` | `openclaw` | SSH username |
| `AGENT_SSH_KEY_PATH` | _(empty)_ | Path to SSH private key (recommended) |
| `AGENT_SSH_PASSWORD` | _(empty)_ | SSH password (not recommended) |
| `AGENT_SSH_PORT` | `22` | SSH port |
| `SSH_TIMEOUT` | `10` | SSH connection timeout in seconds |

### NFS Mounts

| Variable | Default | Description |
|---|---|---|
| `NFS_NOVA_HOST` | `10.1.1.2` | Host where NFS mounts live (Nova) |
| `NFS_MOUNT_OPENCLAW` | `/mnt/openclaw` | OpenClaw NFS mount path |
| `NFS_MOUNT_SHARED` | `/mnt/openclaw-shared` | Shared NFS mount path |
| `NFS_SERVER` | `10.1.40.11` | NFS server IP |

### General

| Variable | Default | Description |
|---|---|---|
| `LOG_LEVEL` | `INFO` | Logging level: DEBUG, INFO, WARNING, ERROR |
| `HTTP_TIMEOUT` | `30` | HTTP request timeout in seconds |

---

## Example Claude Interactions

### Morning cluster check

> **You:** Check the cluster health and tell me if anything needs attention.

Claude calls `get_cluster_health()` → `get_proxmox_alerts()` → `get_truenas_alerts()` → `get_prometheus_alerts()` and gives you a synthesized status report with actionable items.

---

### NFS mount debugging

> **You:** The openclaw NFS mount has been failing again. Can you check it and tell me what's wrong?

Claude calls `check_nfs_mounts()` which tests both mounts for actual read/write I/O, detects stale NFS handles vs. unmounted vs. permission errors, and suggests the correct remediation.

---

### Security triage

> **You:** Show me any critical Wazuh alerts from the last 6 hours across the cluster.

Claude calls `get_recent_alerts(hours=6)` and `get_wazuh_agents()` to cross-reference which agents are connected, then summarizes the alerts by severity with agent context.

---

### VM troubleshooting

> **You:** VM 105 on mira seems slow. What's its current CPU and memory usage?

Claude calls `get_vm_status(node="mira", vmid=105)` and returns detailed resource utilization. If you ask it to restart: "Restart VM 105 on mira" → Claude calls `restart_vm` with `confirm=False` first, presents the confirmation request to you, then re-calls with `confirm=True` only after you approve.

---

### Infrastructure audit

> **You:** Give me a full inventory of everything running on nova.

Claude calls `list_vms(node="nova")` and returns every VM and container with status, CPU, memory, and uptime — the same data you'd get from `pvesh get /nodes/pve/qemu` but without leaving your chat window.

---

### Prometheus alert routing

> **You:** What alerts are currently firing in Prometheus and which nodes are affected?

Claude calls `get_prometheus_alerts()` → cross-references instances with `get_prometheus_targets()` → maps alert instances back to cluster nodes by IP.

---

## Security Model

**Read-only by default.** All query tools (everything except `restart_vm`) are non-destructive GET operations. They cannot modify cluster state.

**Destructive operations require explicit confirmation.** `restart_vm` will refuse to execute unless `confirm=True` is passed explicitly. When Claude calls this tool without confirmation, it receives an error response prompting it to confirm with you first — Claude will present the confirmation to you in the chat.

**Credentials never leave your machine.** All API tokens, passwords, and SSH keys are loaded from environment variables on the machine running the MCP server. They are never sent to Anthropic or stored in Claude's context.

**Principle of least privilege.** Each subsystem uses the minimum API permissions required:
- Proxmox: `VM.Audit` + `Datastore.Audit` + `Sys.Audit` (read-only token)
- TrueNAS: read-only API key
- OPNsense: read-only API user
- Wazuh: `agents:read` + `alerts:read` permissions

**No outbound connections.** The server only communicates with your local cluster IPs. No data leaves your network.

---

## Development

### Run tests

```bash
pip install -e ".[dev]"
pytest tests/ -v
```

### Project structure

```
aegis-cluster-mcp/
├── src/aegis_mcp/
│   ├── server.py       # MCP server, tool registration, dispatch
│   ├── proxmox.py      # Proxmox API client (proxmoxer)
│   ├── truenas.py      # TrueNAS API client (httpx)
│   ├── opnsense.py     # OPNsense API client (httpx)
│   ├── prometheus.py   # Prometheus API client (httpx)
│   ├── wazuh.py        # Wazuh API client (httpx + JWT auth)
│   └── ssh_health.py   # SSH health checks (paramiko)
├── config/
│   └── .env.example    # Credential reference
├── docs/
│   └── tools.md        # Full tool reference with example output
├── tests/
│   └── test_tools.py   # Unit tests with mocked responses
└── pyproject.toml
```

### Adding a new tool

1. Add the implementation function to the relevant module (`proxmox.py`, `truenas.py`, etc.)
2. Register the tool in `server.py` — add to `TOOLS` list and add a dispatch case in `call_tool()`
3. Add tests to `tests/test_tools.py`
4. Document in `docs/tools.md`

---

## Cluster Reference

| Host | IP | Role |
|---|---|---|
| Nova (PROXMOX-1) | `10.1.1.2` | Primary Proxmox node, TrueNAS host |
| Mira (PROXMOX-2) | `10.1.1.4` | Proxmox node |
| Orin (PROXMOX-3) | `10.1.1.5` | Proxmox node |
| TrueNAS | `10.1.1.11` | ZFS storage (VM 200 on Nova) |
| OPNsense | `10.1.1.1` | Firewall / gateway |
| Prometheus/Grafana | `10.1.70.25` | Monitoring stack |
| Wazuh | `10.1.1.26` | SIEM |
| Agent Nova | `10.1.20.21` | OpenClaw agent VM on Nova |
| Agent Mira | `10.1.20.22` | OpenClaw agent VM on Mira |
| Agent Orin | `10.1.20.23` | OpenClaw agent VM on Orin |
| Jasper | `10.1.1.150` | Gaming PC, runs OpenClaw main agent |
| NFS Server | `10.1.40.11` | NFS storage server |

---

## License

MIT
