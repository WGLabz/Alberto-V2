"""Unit tests for P0-06: WAL SQLite connection factory and PRAGMA user_version migrations."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from alberto.core import (
    Settings,
    apply_migrations,
    get_user_version,
    migrate_bot_sessions_db,
    migrate_control_databases,
    open_sqlite,
)

EXPECTED_CONTROL_TABLES: dict[str, set[str]] = {
    "registry": {
        "integration_instances",
        "llm_endpoints",
        "integration_manifests",
        "integration_tools",
        "agents",
        "agent_prompt_versions",
        "agent_runtime_configs",
        "agent_tool_permissions",
        "remote_agents",
    },
    "vault": {"integration_credentials"},
    "auth": {"system_settings", "users", "client_sessions", "user_relationships"},
    "automation": {
        "event_rules",
        "scheduled_jobs",
        "approvals",
        "uploaded_files",
        "scouts",
        "scout_runs",
        "attention_items",
        "harvest_recipes",
        "harvest_items",
        "harvest_runs",
        "harvest_run_steps",
        "harvest_settings",
        "goals",
        "learning_settings",
        "learning_proposals",
    },
    "clock": {"clock_items"},
    "runtime_state": {"worker_instances", "event_bus_dlq"},
    "audit_logs": {"activity_log"},
}

EXPECTED_CONTROL_VERSIONS: dict[str, int] = {
    "registry": 3,
    "vault": 1,
    "auth": 5,
    "automation": 9,
    "clock": 1,
    "runtime_state": 2,
    "audit_logs": 1,
}


async def _list_tables(db_path: Path) -> set[str]:
    async with open_sqlite(db_path) as conn:
        async with conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';"
        ) as cur:
            return {str(row["name"]) for row in await cur.fetchall()}


async def test_migrate_all_six_control_dbs_and_idempotency(tmp_path: Path) -> None:
    cfg = Settings(_env_file=None, data_dir=tmp_path / "data", backup_dir=tmp_path / "backups")

    versions = await migrate_control_databases(cfg)
    assert versions == EXPECTED_CONTROL_VERSIONS

    # Verify WAL mode, FK enforcement, and exact table inventory (19 total)
    total_tables = 0
    for db_name, expected in EXPECTED_CONTROL_TABLES.items():
        db_path = cfg.control_db_path(db_name)  # type: ignore[arg-type]
        assert db_path.exists()
        tables = await _list_tables(db_path)
        assert tables == expected
        total_tables += len(tables)

        async with open_sqlite(db_path) as conn:
            async with conn.execute("PRAGMA journal_mode;") as cur:
                row = await cur.fetchone()
                assert row is not None and str(row[0]).lower() == "wal"
            async with conn.execute("PRAGMA foreign_keys;") as cur:
                row = await cur.fetchone()
                assert row is not None and int(row[0]) == 1
            assert await get_user_version(conn) == EXPECTED_CONTROL_VERSIONS[db_name]

    assert total_tables == 33

    # Second run must be a clean no-op
    versions_again = await migrate_control_databases(cfg)
    assert versions_again == versions


async def test_registry_enforces_one_to_one_and_foreign_keys(tmp_path: Path) -> None:
    cfg = Settings(_env_file=None, data_dir=tmp_path / "data", backup_dir=tmp_path / "backups")
    await migrate_control_databases(cfg)
    registry_db = cfg.control_db_path("registry")

    async with open_sqlite(registry_db) as conn:
        # FK violation: unknown integration_instance_id
        with pytest.raises(sqlite3.IntegrityError):
            await conn.execute(
                "INSERT INTO integration_manifests"
                "(integration_instance_id, manifest_version, schema_hash) "
                "VALUES ('missing_int', 1, 'abc')"
            )

        # Create integration instance + first active specialist agent
        await conn.execute(
            "INSERT INTO integration_instances"
            "(id, provider_id, display_label, integration_type, auth_method) "
            "VALUES ('int_tasks_1', 'custom_mcp', 'Tasks', 'mcp_stdio', 'none')"
        )
        insert_agent = (
            "INSERT INTO agents"
            "(id, name, role, kind, integration_instance_id, lifecycle_status, "
            "category, summary, trust_zone) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
        )
        await conn.execute(
            insert_agent,
            (
                "agent_tasks_1",
                "Tasks Bot",
                "specialist",
                "llm_agent",
                "int_tasks_1",
                "active",
                "utility",
                "Manages tasks",
                "trusted_local",
            ),
        )

        # 1:1 partial unique index blocks second non-archived agent on same integration
        with pytest.raises(sqlite3.IntegrityError):
            await conn.execute(
                insert_agent,
                (
                    "agent_tasks_2",
                    "Dup Bot",
                    "specialist",
                    "llm_agent",
                    "int_tasks_1",
                    "pending_review",
                    "utility",
                    "Dup",
                    "trusted_local",
                ),
            )

        # Archiving first agent allows creating a replacement primary specialist
        await conn.execute(
            "UPDATE agents SET lifecycle_status = 'archived' WHERE id = 'agent_tasks_1'"
        )
        await conn.execute(
            insert_agent,
            (
                "agent_tasks_2",
                "Tasks Bot v2",
                "specialist",
                "llm_agent",
                "int_tasks_1",
                "active",
                "utility",
                "Replacement",
                "trusted_local",
            ),
        )


async def test_bot_sessions_db_migration_and_cascade(tmp_path: Path) -> None:
    cfg = Settings(_env_file=None, data_dir=tmp_path / "data", backup_dir=tmp_path / "backups")
    ver = await migrate_bot_sessions_db("tasks-bot", cfg)
    assert ver == 3

    sessions_db = cfg.bot_sessions_db_path("tasks-bot")
    tables = await _list_tables(sessions_db)
    assert tables == {"sessions", "messages", "usage_ledger", "session_compactions"}

    async with open_sqlite(sessions_db) as conn:
        await conn.execute("INSERT INTO sessions(id, title) VALUES ('sess_1', 'Test')")
        await conn.execute(
            "INSERT INTO messages(id, session_id, role, content) "
            "VALUES ('msg_1', 'sess_1', 'user', 'hello')"
        )
        await conn.execute("DELETE FROM sessions WHERE id = 'sess_1'")
        async with conn.execute("SELECT COUNT(*) FROM messages") as cur:
            row = await cur.fetchone()
            assert row is not None and int(row[0]) == 0


async def test_incremental_forward_only_migration(tmp_path: Path) -> None:
    mig_dir = tmp_path / "migs"
    mig_dir.mkdir()
    (mig_dir / "0001_init.sql").write_text(
        "CREATE TABLE items (id TEXT PRIMARY KEY);", encoding="utf-8"
    )
    db_path = tmp_path / "custom.db"

    assert await apply_migrations(db_path, mig_dir) == 1

    (mig_dir / "0002_add_note.sql").write_text(
        "ALTER TABLE items ADD COLUMN note TEXT;", encoding="utf-8"
    )
    assert await apply_migrations(db_path, mig_dir) == 2
    assert await apply_migrations(db_path, mig_dir) == 2
