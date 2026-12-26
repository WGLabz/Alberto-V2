# {{display_label}} Skills

## IPLoom Network & IPAM Playbook

### Overview, Devices & Connectivity
- `get_network_overview`: High-level snapshot — device counts, trust summary, pending offline queue, and latest WAN status.
- `list_devices(status, device_type, search, limit)`: List discovered devices (`status`: `'online'|'offline'`).
- `get_device(device_id)`: Detailed metadata, open ports, discovery sources, and recent connectivity transitions for one device.
- `get_pending_offline`: Devices buffered in the offline grace queue awaiting confirmation.
- `get_connectivity_events(device_id, limit)`: Recent online/offline status transitions.
- `list_groups`: Household/logical device groups with member/online counts and group schedules/quotas.
- `get_device_policies(device_id)`: Access schedules, data quotas, current usage, and manual block flags.

### WAN, Monitors & Scans
- `get_wan_status`: Latest WAN & gateway probe status, 24h uptime %, p95 latency, and public IPv4.
- `get_wan_speedtests(limit)`: Recent speedtest runs (download/upload Mbps, idle/loaded latency, jitter).
- `list_service_monitors`: Local HTTP(S), TCP port, and TLS certificate monitors with latest status and 24h uptime.
- `list_scans(limit)`: Recent network discovery scans and their status.
- `get_integration_health`: Enabled/verified/last_sync status for upstream integrations (`openwrt`, `adguard`, `pihole`, `deco`, `tailscale`).

### Traffic, DNS & Security Analytics
- `get_traffic_summary(range, limit)`: Delta-accurate download/upload bytes, avg per active device, peak hour, and top consumers (`range`: `'24h'|'7d'|'30d'|'ytd'|'all'`).
- `get_app_data_usage(range, limit, device_id, group_id)`: Per-app / per-website real byte totals from OpenWrt `flowd`/`conntrack`, DNS/CDN attribution coverage, unmapped bytes, and `nlbwmon` parity %.
- `get_dns_summary(range, limit)`: DNS totals, block rate, avg latency, top queried & blocked sites (with top callers), and top clients.
- `get_dns_anomalies(range)`: Active DNS threat/behavior anomalies (NXDOMAIN/DGA, tunneling, beaconing, DoH bypass, volume spikes).
- `get_usage_peak_hours(kind, range, tz_offset)`: Peak day×hour slots for `'traffic'`, `'dns'`, or `'flaps'`.
- `compare_devices(device_ids, metric, range)`: Compare hourly `'traffic'` or `'dns'` usage across up to 3 devices.
- `get_security_score`: Live Network Health Score (0–100, grade A–D) and remediation counts.

## Best Practices
- When tools are deferred behind `search_tools` / `invoke_tool`, inspect exact tool names and parameter schemas first.
- Use `list_devices(search=...)` to resolve a hostname/IP/device name to `device_id` before calling `get_device` or `compare_devices`.
- For "who is using the most bandwidth / DNS?", prefer `get_traffic_summary` and `get_dns_summary` with an explicit `range` (`'24h'`, `'7d'`, `'30d'`); for "which apps or websites use the most data?", use `get_app_data_usage`.
