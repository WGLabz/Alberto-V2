"""Shared typed repository helpers for registry.db (agents, llm_endpoints, integrations)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from alberto.core.bot_files import ensure_bot_prompt_files
from alberto.core.config import Settings, get_settings
from alberto.core.db import open_sqlite

AgentRole = Literal["master", "specialist"]
AgentKind = Literal["llm_agent", "deterministic_helper"]
TrustZone = Literal["orchestrator", "trusted_local", "untrusted_input", "remote_untrusted"]
RuntimeType = Literal["master_graph", "langgraph_agent", "deep_agent", "deterministic_js"]


async def register_agent(
    *,
    agent_id: str,
    name: str,
    role: AgentRole = "specialist",
    kind: AgentKind = "llm_agent",
    builtin: bool = False,
    category: str = "general",
    summary: str = "",
    tags: list[str] | None = None,
    capabilities: list[str] | None = None,
    trust_zone: TrustZone = "trusted_local",
    runtime_type: RuntimeType = "langgraph_agent",
    allow_shell: bool = False,
    allow_host_fs: bool = False,
    llm_endpoint_id: str | None = None,
    model_name: str | None = None,
    settings: Settings | None = None,
) -> str:
    """Idempotently register an agent and its v1 runtime config in registry.db."""
    cfg = settings or get_settings()
    ep_id = llm_endpoint_id or cfg.default_llm_endpoint_id
    model = model_name or cfg.default_llm_model

    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT OR IGNORE INTO agents(
                    id, name, role, kind, builtin, lifecycle_status,
                    category, tags_json, capabilities_json, summary,
                    trust_zone, allow_shell, allow_host_fs, active_runtime_version
                ) VALUES (?, ?, ?, ?, ?, 'active', ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (
                    agent_id,
                    name,
                    role,
                    kind,
                    1 if builtin else 0,
                    category,
                    json.dumps(tags or []),
                    json.dumps(capabilities or []),
                    summary,
                    trust_zone,
                    1 if allow_shell else 0,
                    1 if allow_host_fs else 0,
                ),
            )
            async with conn.execute(
                "SELECT 1 FROM llm_endpoints WHERE id = ?",
                (ep_id,),
            ) as cur:
                has_ep = await cur.fetchone() is not None
            await conn.execute(
                """
                INSERT OR IGNORE INTO agent_runtime_configs(
                    agent_id, version, runtime_type, llm_endpoint_id, model_name
                ) VALUES (?, 1, ?, ?, ?)
                """,
                (agent_id, runtime_type, ep_id if has_ep else None, model),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
    ensure_bot_prompt_files(agent_id, name=name, summary=summary, settings=cfg)
    return agent_id


async def list_agents(settings: Settings | None = None) -> list[dict[str, Any]]:
    """Return all non-archived agents with active runtime model info from registry.db."""
    cfg = settings or get_settings()
    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        async with conn.execute(
            """
            SELECT a.id, a.name, a.role, a.category, a.summary, a.lifecycle_status,
                   a.avatar_style, rc.runtime_type, rc.llm_endpoint_id, rc.model_name
            FROM agents a
            LEFT JOIN agent_runtime_configs rc
              ON rc.agent_id = a.id AND rc.version = a.active_runtime_version
            WHERE a.lifecycle_status != 'archived'
            ORDER BY a.id ASC
            """
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def patch_agent_runtime(
    agent_id: str,
    *,
    llm_endpoint_id: str | None = None,
    model_name: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any] | None:
    """Update latest agent_runtime_configs row; returns None if agent has no runtime config."""
    cfg = settings or get_settings()
    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            async with conn.execute(
                "SELECT * FROM agent_runtime_configs WHERE agent_id = ? "
                "ORDER BY version DESC LIMIT 1",
                (agent_id,),
            ) as cur:
                row = await cur.fetchone()
            if row is None:
                await conn.execute("ROLLBACK;")
                return None
            new_ep = llm_endpoint_id or row["llm_endpoint_id"]
            new_model = model_name or row["model_name"]
            await conn.execute(
                """
                UPDATE agent_runtime_configs
                SET llm_endpoint_id = ?, model_name = ?
                WHERE agent_id = ? AND version = ?
                """,
                (new_ep, new_model, agent_id, row["version"]),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
    return {
        "agent_id": agent_id,
        "llm_endpoint_id": new_ep,
        "model_name": new_model,
    }


async def list_llm_endpoints(settings: Settings | None = None) -> list[dict[str, Any]]:
    """Return all configured LLM endpoints ordered by id."""
    cfg = settings or get_settings()
    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        async with conn.execute("SELECT * FROM llm_endpoints ORDER BY id ASC") as cur:
            return [dict(r) for r in await cur.fetchall()]


async def get_llm_endpoint(
    endpoint_id: str, settings: Settings | None = None
) -> dict[str, Any] | None:
    """Fetch a single LLM endpoint by id."""
    cfg = settings or get_settings()
    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        async with conn.execute(
            "SELECT * FROM llm_endpoints WHERE id = ?", (endpoint_id,)
        ) as cur:
            row = await cur.fetchone()
    return dict(row) if row is not None else None


async def upsert_llm_endpoint(
    *,
    endpoint_id: str,
    display_name: str,
    provider_type: str,
    base_url: str | None,
    default_model: str | None,
    is_default_master: bool = False,
    is_default_specialist: bool = False,
    extra_config: dict[str, Any] | None = None,
    ignore_existing: bool = False,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Insert or update an LLM endpoint in registry.db."""
    cfg = settings or get_settings()
    sql = (
        """
        INSERT OR IGNORE INTO llm_endpoints(
            id, display_name, provider_type, base_url, default_model,
            is_default_master, is_default_specialist, extra_config_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """
        if ignore_existing
        else """
        INSERT INTO llm_endpoints(
            id, display_name, provider_type, base_url, default_model,
            is_default_master, is_default_specialist, extra_config_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            display_name = excluded.display_name,
            provider_type = excluded.provider_type,
            base_url = excluded.base_url,
            default_model = excluded.default_model,
            is_default_master = excluded.is_default_master,
            is_default_specialist = excluded.is_default_specialist,
            extra_config_json = excluded.extra_config_json,
            updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
        """
    )
    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                sql,
                (
                    endpoint_id,
                    display_name,
                    provider_type,
                    base_url,
                    default_model,
                    1 if is_default_master else 0,
                    1 if is_default_specialist else 0,
                    json.dumps(extra_config or {}),
                ),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
    return {"id": endpoint_id, "provider_type": provider_type}


async def list_integrations(settings: Settings | None = None) -> list[dict[str, Any]]:
    """Return all connected integration_instances ordered newest first."""
    cfg = settings or get_settings()
    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        async with conn.execute(
            "SELECT * FROM integration_instances ORDER BY created_at DESC"
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def get_agent_lifecycle_status(reg_db: Path, agent_id: str) -> str | None:
    async with open_sqlite(reg_db) as conn:
        async with conn.execute(
            "SELECT lifecycle_status FROM agents WHERE id = ?", (agent_id,)
        ) as cur:
            row = await cur.fetchone()
    return str(row["lifecycle_status"]) if row is not None else None


async def list_specialist_agents(reg_db: Path) -> list[dict[str, Any]]:
    async with open_sqlite(reg_db) as conn:
        async with conn.execute(
            """
            SELECT id, name, category, tags_json, capabilities_json, summary, lifecycle_status
            FROM agents
            WHERE role != 'master' AND lifecycle_status != 'archived'
            ORDER BY id ASC
            """
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def fetch_agent_boot_records(
    reg_db: Path, agent_id: str, default_llm_endpoint_id: str
) -> dict[str, Any] | None:
    """Fetch agent + runtime + prompt + endpoint + integration + tool permissions in one read."""
    async with open_sqlite(reg_db) as conn:
        async with conn.execute("SELECT * FROM agents WHERE id = ?", (agent_id,)) as cur:
            agent = await cur.fetchone()
        if agent is None:
            return None

        runtime_ver = int(agent["active_runtime_version"])
        prompt_ver = (
            int(agent["active_prompt_version"])
            if agent["active_prompt_version"] is not None
            else None
        )

        async with conn.execute(
            "SELECT * FROM agent_runtime_configs WHERE agent_id = ? AND version = ?",
            (agent_id, runtime_ver),
        ) as cur:
            rt = await cur.fetchone()
        if rt is None:
            raise KeyError(f"Runtime config v{runtime_ver} missing for {agent_id}")

        prompt_row: dict[str, Any] | None = None
        if prompt_ver is not None:
            async with conn.execute(
                "SELECT layer2_specialist_text, layer3_user_text "
                "FROM agent_prompt_versions WHERE agent_id = ? AND version = ?",
                (agent_id, prompt_ver),
            ) as cur:
                prow = await cur.fetchone()
                if prow is not None:
                    prompt_row = dict(prow)

        endpoint_id = str(rt["llm_endpoint_id"] or default_llm_endpoint_id)
        async with conn.execute(
            "SELECT * FROM llm_endpoints WHERE id = ?", (endpoint_id,)
        ) as cur:
            ep_row = await cur.fetchone()

        int_row: dict[str, Any] | None = None
        perm_rows: list[dict[str, Any]] | None = None
        int_id = agent["integration_instance_id"]
        if int_id is not None:
            async with conn.execute(
                "SELECT * FROM integration_instances WHERE id = ?", (int_id,)
            ) as cur:
                ir = await cur.fetchone()
                if ir is not None:
                    int_row = dict(ir)
            async with conn.execute(
                "SELECT tool_name, enabled, requires_approval, quarantined "
                "FROM agent_tool_permissions WHERE agent_id = ? ORDER BY tool_name",
                (agent_id,),
            ) as cur:
                perm_rows = [dict(r) for r in await cur.fetchall()]

    return {
        "agent": dict(agent),
        "runtime": dict(rt),
        "runtime_ver": runtime_ver,
        "prompt_ver": prompt_ver,
        "prompt": prompt_row,
        "endpoint_id": endpoint_id,
        "endpoint": dict(ep_row) if ep_row is not None else None,
        "integration": int_row,
        "tool_permissions": perm_rows,
    }


async def list_prompt_version_rows(reg_db: Path, agent_id: str) -> list[dict[str, Any]]:
    async with open_sqlite(reg_db) as conn:
        async with conn.execute(
            "SELECT * FROM agent_prompt_versions WHERE agent_id = ? ORDER BY version DESC",
            (agent_id,),
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def save_prompt_version_atomic(
    reg_db: Path,
    *,
    agent_id: str,
    layer2_specialist_text: str | None,
    layer3_user_text: str | None,
    origin: str,
) -> tuple[int, str, str, str, str]:
    """Insert next active prompt version; returns (new_ver, prev_l2, new_l2, prev_l3, new_l3)."""
    async with open_sqlite(reg_db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            async with conn.execute(
                "SELECT * FROM agent_prompt_versions WHERE agent_id = ? "
                "ORDER BY version DESC LIMIT 1",
                (agent_id,),
            ) as cur:
                latest = await cur.fetchone()
            prev_ver = int(latest["version"]) if latest is not None else 0
            prev_l2 = str(latest["layer2_specialist_text"]) if latest is not None else ""
            prev_l3 = str(latest["layer3_user_text"]) if latest is not None else ""
            manifest_ver = latest["manifest_version"] if latest is not None else None

            new_ver = prev_ver + 1
            new_l2 = layer2_specialist_text if layer2_specialist_text is not None else prev_l2
            new_l3 = layer3_user_text if layer3_user_text is not None else prev_l3
            is_user_mod = 1 if (origin == "user_edited" or bool(new_l3)) else 0

            await conn.execute(
                "UPDATE agent_prompt_versions SET status = 'superseded' "
                "WHERE agent_id = ? AND status = 'active'",
                (agent_id,),
            )
            await conn.execute(
                """
                INSERT INTO agent_prompt_versions(
                    agent_id, version, manifest_version, origin, status,
                    layer2_specialist_text, layer3_user_text, is_user_modified
                ) VALUES (?, ?, ?, ?, 'active', ?, ?, ?)
                """,
                (agent_id, new_ver, manifest_ver, origin, new_l2, new_l3, is_user_mod),
            )
            await conn.execute(
                "UPDATE agents SET active_prompt_version = ?, "
                "updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id = ?",
                (new_ver, agent_id),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
    return new_ver, prev_l2, new_l2, prev_l3, new_l3


async def get_prompt_version_texts(
    reg_db: Path, *, agent_id: str, target_version: int
) -> tuple[str, str] | None:
    async with open_sqlite(reg_db) as conn:
        async with conn.execute(
            "SELECT layer2_specialist_text, layer3_user_text "
            "FROM agent_prompt_versions WHERE agent_id = ? AND version = ?",
            (agent_id, target_version),
        ) as cur:
            row = await cur.fetchone()
    if row is None:
        return None
    return str(row["layer2_specialist_text"]), str(row["layer3_user_text"])
