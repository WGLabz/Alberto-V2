# {{display_label}} Skills

## Smart-Home Playbook
{{tool_bullets}}

## Best Practices
- When tools are deferred behind `search_tools` / `invoke_tool`, call `search_tools` first to inspect exact tool names and parameter schemas before calling `invoke_tool`.
- For domain counts or summaries (e.g. "how many lights are on"), call `ha_get_overview` with `domains` filter (e.g. `{"domains": ["light"]}`) or `{}` for all domains — it returns exact per-domain on/off counts in one fast call.
- To list entities by domain, room, or state, call `ha_search` with `domain_filter`, `area_filter`, and/or `state_filter` (e.g. `{"domain_filter": "light", "state_filter": "on"}`) — never pass wildcards like `light.*` or `*` to `ha_get_state` or `ha_get_entity`.
- Pass exact `entity_id` (or a list of exact IDs) to `ha_get_state` (e.g. `{"entity_id": "light.kitchen"}`); use `ha_get_history` for trends and past sensor readings.
- Use `ha_get_logs`, `ha_get_system_health`, and `ha_get_automation_traces` to diagnose errors, offline integrations, or misbehaving automations.
- Group readings by room or area when summarizing multiple sensors, and flag unreachable or `unavailable` entities clearly.
- Do not call `ha_get_skill_guide` for routine device queries or toggles (it returns a very large guide). Only use it if explicitly asked to author complex YAML automations or dashboards.
