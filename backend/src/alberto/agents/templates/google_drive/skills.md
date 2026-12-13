# {{display_label}} Skills

## Google Drive Playbook
- If deferred tool search is active, call `search_tools(query)` to inspect schemas and `invoke_tool(tool_name, arguments)` to run tools immediately.
- **Find Files:** Search with small `pageSize: 10` and targeted name/folder filters (e.g. `parentId = 'root'` for top-level Drive items).
- **Read / Summarize:** Inspect metadata first, then read content only for the specific files requested.
