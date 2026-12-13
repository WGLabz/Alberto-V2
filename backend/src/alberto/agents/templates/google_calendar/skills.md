# {{display_label}} Skills

## Google Calendar Playbook
- **Check Schedule:** Use `list_events` with `calendarId: "primary"` and ISO-8601 `timeMin` / `timeMax` bounds.
- **Find Free Time:** Use `suggest_time` or `list_events` before proposing meeting slots.
- **Create / Update Events:** Pass `calendarId: "primary"`, `summary`, `startTime`, `endTime`, and optional `description` / `attendees`.

## Connected MCP Tools
{{tool_bullets}}
