# {{display_label}} Skills

## Gmail Playbook
- Use `search_tools(query)` to inspect exact input schemas and `invoke_tool(tool_name, arguments)` to run tools.
- **Triage Unread:** Search with `is:unread newer_than:1d` and `maxResults: 5`.
- **Read Message:** Use `get_message` or `get_thread` with `messageFormat: "PLAIN_TEXT"` (avoid raw HTML unless requested).
- **Draft / Send:** Prefer `create_draft` or `send_message` (HITL approval enforced automatically).
