"""Security & protocol tests for P0-10: MCPClientManager, allowlist, sort & HITL interrupt()."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, TypedDict

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from alberto.models.domain.mcp import MCPServerConfig, ToolPermission
from alberto.worker import MCPClientManager, ToolPermissionDeniedError

ROOT_DIR = Path(__file__).resolve().parents[3]
TASKS_MCP_SERVER = ROOT_DIR / "backend" / "mcps" / "tasks-mcp" / "server.py"


def _tasks_server_cfg(db_path: Path) -> MCPServerConfig:
    return MCPServerConfig(
        server_id="tasks-mcp",
        transport="stdio",
        command=sys.executable,
        args=[str(TASKS_MCP_SERVER), "--db", str(db_path)],
    )


async def test_mcp_manager_alphabetical_sort_and_allowlist_enforcement(tmp_path: Path) -> None:
    perms = [
        ToolPermission(tool_name="list_tasks", enabled=True, requires_approval=False),
        ToolPermission(tool_name="delete_task", enabled=True, requires_approval=True),
        ToolPermission(tool_name="create_task", enabled=True, requires_approval=False),
        ToolPermission(tool_name="update_task", enabled=False, requires_approval=False),
        ToolPermission(
            tool_name="search_notes", enabled=True, requires_approval=False, quarantined=True
        ),
    ]
    async with MCPClientManager([_tasks_server_cfg(tmp_path / "tasks.db")], perms) as mgr:
        # Discovered list is alphabetically sorted across all 5 tools
        discovered_names = [t.tool_name for t in mgr.discovered_tools()]
        assert discovered_names == sorted(discovered_names)
        assert len(discovered_names) == 5

        # Bound LangChain tools drop disabled + quarantined and preserve alphabetical order
        lc_tools = mgr.build_langchain_tools()
        assert [t.name for t in lc_tools] == ["create_task", "delete_task", "list_tasks"]

        # Direct invocation of disabled or quarantined tool is blocked deterministically
        with pytest.raises(ToolPermissionDeniedError):
            await mgr.call_tool("update_task", {"task_id": "tsk_1", "status": "done"})
        with pytest.raises(ToolPermissionDeniedError):
            await mgr.call_tool("search_notes", {"query": "milk"})


async def test_mcp_manager_hitl_interrupt_deny_toctou_and_approve(tmp_path: Path) -> None:
    perms = [
        ToolPermission(tool_name="list_tasks", enabled=True, requires_approval=False),
        ToolPermission(tool_name="create_task", enabled=True, requires_approval=False),
        ToolPermission(tool_name="delete_task", enabled=True, requires_approval=True),
    ]
    async with MCPClientManager([_tasks_server_cfg(tmp_path / "tasks.db")], perms) as mgr:
        tools = {t.name: t for t in mgr.build_langchain_tools()}

        # Unapproved tool executes directly
        created_raw = await tools["create_task"].ainvoke(
            {"title": "Critical backup", "priority": "high"}
        )
        task_id = json.loads(created_raw)["task"]["id"]

        class _State(TypedDict):
            task_id: str
            tool_output: str

        async def _run_delete(state: _State) -> dict[str, Any]:
            out = await tools["delete_task"].ainvoke({"task_id": state["task_id"]})
            return {"tool_output": str(out)}

        builder: StateGraph[Any] = StateGraph(_State)
        builder.add_node("run_delete", _run_delete)
        builder.add_edge(START, "run_delete")
        builder.add_edge("run_delete", END)
        graph = builder.compile(checkpointer=InMemorySaver())

        # 1. Deny branch: pauses at interrupt, task still exists, resume denied -> task untouched
        cfg_deny = {"configurable": {"thread_id": "thr_deny"}}
        await graph.ainvoke({"task_id": task_id, "tool_output": ""}, config=cfg_deny)
        st = await graph.aget_state(cfg_deny)
        assert st.next == ("run_delete",)
        payload = st.tasks[0].interrupts[0].value
        assert payload["type"] == "approval_required"
        assert payload["tool_name"] == "delete_task"
        expected_hash = payload["tool_args_hash"]

        # Verify task NOT deleted while paused
        listed = json.loads(await tools["list_tasks"].ainvoke({"status": "all"}))
        assert len(listed["tasks"]) == 1

        res_deny = await graph.ainvoke(Command(resume={"approved": False}), config=cfg_deny)
        assert json.loads(res_deny["tool_output"])["status"] == "denied"
        listed_after_deny = json.loads(await tools["list_tasks"].ainvoke({"status": "all"}))
        assert len(listed_after_deny["tasks"]) == 1

        # 2. TOCTOU hash mismatch branch: approved=True with wrong hash -> blocked!
        cfg_toctou = {"configurable": {"thread_id": "thr_toctou"}}
        await graph.ainvoke({"task_id": task_id, "tool_output": ""}, config=cfg_toctou)
        res_toctou = await graph.ainvoke(
            Command(resume={"approved": True, "tool_args_hash": "0" * 64}),
            config=cfg_toctou,
        )
        assert "TOCTOU" in json.loads(res_toctou["tool_output"])["message"]
        listed_after_toctou = json.loads(await tools["list_tasks"].ainvoke({"status": "all"}))
        assert len(listed_after_toctou["tasks"]) == 1

        # 3. Approve branch with matching hash -> executes delete_task on tasks-mcp
        cfg_ok = {"configurable": {"thread_id": "thr_ok"}}
        await graph.ainvoke({"task_id": task_id, "tool_output": ""}, config=cfg_ok)
        res_ok = await graph.ainvoke(
            Command(resume={"approved": True, "tool_args_hash": expected_hash}),
            config=cfg_ok,
        )
        assert json.loads(res_ok["tool_output"])["deleted"] is True
        listed_after_ok = json.loads(await tools["list_tasks"].ainvoke({"status": "all"}))
        assert listed_after_ok["tasks"] == []
