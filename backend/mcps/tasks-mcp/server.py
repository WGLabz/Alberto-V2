"""Self-contained stdio MCP 2.3 server for Phase 0 Tasks & Notes E2E testing.

Exposes 5 tools across all 3 permission classes:
  - read        : list_tasks, search_notes
  - write       : create_task, update_task
  - destructive : delete_task
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations


class TasksStore:
    """Lightweight SQLite WAL store backing tasks-mcp."""

    def __init__(self, db_path: str) -> None:
        self._db_path = db_path
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        if db_path != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL;")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id          TEXT PRIMARY KEY,
                title       TEXT NOT NULL,
                notes       TEXT NOT NULL DEFAULT '',
                status      TEXT NOT NULL DEFAULT 'open'
                            CHECK (status IN ('open', 'done')),
                priority    TEXT NOT NULL DEFAULT 'medium'
                            CHECK (priority IN ('low', 'medium', 'high')),
                created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
                updated_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
            )
            """
        )
        self._conn.commit()

    def list_tasks(self, status: str = "all") -> list[dict[str, Any]]:
        if status in ("open", "done"):
            rows = self._conn.execute(
                "SELECT * FROM tasks WHERE status = ? ORDER BY created_at DESC",
                (status,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM tasks ORDER BY created_at DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def search_notes(self, query: str) -> list[dict[str, Any]]:
        like = f"%{query.strip()}%"
        rows = self._conn.execute(
            "SELECT * FROM tasks WHERE title LIKE ? OR notes LIKE ? ORDER BY updated_at DESC",
            (like, like),
        ).fetchall()
        return [dict(r) for r in rows]

    def create_task(
        self, title: str, notes: str = "", priority: str = "medium"
    ) -> dict[str, Any]:
        if priority not in ("low", "medium", "high"):
            raise ValueError("priority must be one of: low, medium, high")
        task_id = f"tsk_{uuid.uuid4().hex[:10]}"
        self._conn.execute(
            "INSERT INTO tasks(id, title, notes, priority) VALUES (?, ?, ?, ?)",
            (task_id, title.strip(), notes, priority),
        )
        self._conn.commit()
        row = self._conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return dict(row)

    def update_task(
        self,
        task_id: str,
        *,
        title: str | None = None,
        notes: str | None = None,
        status: str | None = None,
        priority: str | None = None,
    ) -> dict[str, Any] | None:
        if status is not None and status not in ("open", "done"):
            raise ValueError("status must be 'open' or 'done'")
        if priority is not None and priority not in ("low", "medium", "high"):
            raise ValueError("priority must be one of: low, medium, high")

        existing = self._conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if existing is None:
            return None

        new_title = title.strip() if title is not None else str(existing["title"])
        new_notes = notes if notes is not None else str(existing["notes"])
        new_status = status if status is not None else str(existing["status"])
        new_priority = priority if priority is not None else str(existing["priority"])

        self._conn.execute(
            """
            UPDATE tasks
            SET title = ?, notes = ?, status = ?, priority = ?,
                updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
            WHERE id = ?
            """,
            (new_title, new_notes, new_status, new_priority, task_id),
        )
        self._conn.commit()
        row = self._conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return dict(row)

    def delete_task(self, task_id: str) -> bool:
        cur = self._conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        self._conn.commit()
        return cur.rowcount > 0


def build_server(db_path: str) -> MCPServer:
    """Construct the tasks-mcp MCPServer instance."""
    store = TasksStore(db_path)
    server = MCPServer("tasks-mcp")

    @server.tool(
        annotations=ToolAnnotations(
            title="List Tasks",
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        )
    )
    def list_tasks(status: str = "all") -> str:
        """List tasks filtered by status ('all', 'open', or 'done')."""
        return json.dumps({"tasks": store.list_tasks(status=status)})

    @server.tool(
        annotations=ToolAnnotations(
            title="Search Notes",
            read_only_hint=True,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        )
    )
    def search_notes(query: str) -> str:
        """Search tasks and notes by case-insensitive substring match."""
        return json.dumps({"matches": store.search_notes(query=query)})

    @server.tool(
        annotations=ToolAnnotations(
            title="Create Task",
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=False,
        )
    )
    def create_task(title: str, notes: str = "", priority: str = "medium") -> str:
        """Create a new task with title, optional notes, and priority ('low'|'medium'|'high')."""
        task = store.create_task(title=title, notes=notes, priority=priority)
        return json.dumps({"task": task})

    @server.tool(
        annotations=ToolAnnotations(
            title="Update Task",
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=True,
            open_world_hint=False,
        )
    )
    def update_task(
        task_id: str,
        title: str | None = None,
        notes: str | None = None,
        status: str | None = None,
        priority: str | None = None,
    ) -> str:
        """Update an existing task's title, notes, status ('open'|'done'), or priority."""
        updated = store.update_task(
            task_id,
            title=title,
            notes=notes,
            status=status,
            priority=priority,
        )
        if updated is None:
            return json.dumps({"error": "not_found", "task_id": task_id})
        return json.dumps({"task": updated})

    @server.tool(
        annotations=ToolAnnotations(
            title="Delete Task",
            read_only_hint=False,
            destructive_hint=True,
            idempotent_hint=True,
            open_world_hint=False,
        )
    )
    def delete_task(task_id: str) -> str:
        """Permanently delete a task by task_id (destructive operation)."""
        deleted = store.delete_task(task_id)
        return json.dumps({"deleted": deleted, "task_id": task_id})

    return server


def main() -> int:
    parser = argparse.ArgumentParser(description="Alberto v2 Phase 0 tasks-mcp stdio server")
    parser.add_argument(
        "--db",
        default=os.environ.get("TASKS_MCP_DB_PATH", ":memory:"),
        help="SQLite DB path (defaults to TASKS_MCP_DB_PATH or ':memory:')",
    )
    args = parser.parse_args()
    server = build_server(args.db)
    server.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
