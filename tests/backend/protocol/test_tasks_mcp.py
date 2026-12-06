"""Protocol tests for P0-08: self-contained tasks-mcp stdio server."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT_DIR = Path(__file__).resolve().parents[3]
TASKS_MCP_SERVER = ROOT_DIR / "backend" / "mcps" / "tasks-mcp" / "server.py"


def _parse_text_json(call_result: Any) -> dict[str, Any]:
    text = "\n".join(getattr(b, "text", str(b)) for b in call_result.content)
    return dict(json.loads(text))


async def test_tasks_mcp_stdio_discovery_annotations_and_crud(tmp_path: Path) -> None:
    db_file = tmp_path / "tasks.db"
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(TASKS_MCP_SERVER), "--db", str(db_file)],
    )

    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()

        listed = await session.list_tools()
        tools = {t.name: t for t in listed.tools}
        assert set(tools.keys()) == {
            "list_tasks",
            "search_notes",
            "create_task",
            "update_task",
            "delete_task",
        }

        # Verify MCP annotations match read / write / destructive classes
        assert tools["list_tasks"].annotations is not None
        assert tools["list_tasks"].annotations.read_only_hint is True
        assert tools["search_notes"].annotations is not None
        assert tools["search_notes"].annotations.read_only_hint is True
        assert tools["create_task"].annotations is not None
        assert tools["create_task"].annotations.read_only_hint is False
        assert tools["create_task"].annotations.destructive_hint is False
        assert tools["delete_task"].annotations is not None
        assert tools["delete_task"].annotations.destructive_hint is True

        # Create
        created = _parse_text_json(
            await session.call_tool(
                "create_task",
                {"title": "Buy milk", "notes": "Oat milk from market", "priority": "high"},
            )
        )
        task_id = created["task"]["id"]
        assert created["task"]["status"] == "open"
        assert created["task"]["priority"] == "high"

        # List & Search
        open_list = _parse_text_json(await session.call_tool("list_tasks", {"status": "open"}))
        assert len(open_list["tasks"]) == 1
        found = _parse_text_json(await session.call_tool("search_notes", {"query": "oat"}))
        assert len(found["matches"]) == 1
        assert found["matches"][0]["id"] == task_id

        # Update
        updated = _parse_text_json(
            await session.call_tool("update_task", {"task_id": task_id, "status": "done"})
        )
        assert updated["task"]["status"] == "done"

        # Delete
        deleted = _parse_text_json(await session.call_tool("delete_task", {"task_id": task_id}))
        assert deleted["deleted"] is True

        after = _parse_text_json(await session.call_tool("list_tasks", {"status": "all"}))
        assert after["tasks"] == []
