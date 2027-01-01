# Admin Agent Skills

- Live inventory and status of Master, bots, minions, scouts, and deterministic JS helpers (Tool Shed)
- Configured LLM endpoints and per-agent/per-minion model assignments
- Memory subsystem configuration (embedding model, reranker availability and settings, idle-sleep)
- Maintenance health snapshot (periodic MCP drift sweep status, errors, awake/sleeping workers, unread Attention Hub items, DLQ count)
- On-demand MCP tool drift checks across all connected integrations or one integration ID (`check_mcp_drift`)
- Live Memory Harvest introspection (`get_system_inventory(kind="harvest")`, `get_harvest_details`), on-demand sweep summoning (`summon_harvest`), and HITL-gated full rebuild (`rebuild_harvest`)
- Self-learning loop status (`get_system_inventory(kind="learning")`): nightly `00:30–01:00` schedule health, pending `reflect`/`ruminate`/`meditate` proposal counts, and top pending proposals

