"""Shared typed repository helpers for registry.db (agents, llm_endpoints, integrations)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from alberto.core.bot_files import ensure_bot_prompt_files
from alberto.core.config import Settings, get_settings
from alberto.core.db import open_sqlite

AgentRole = Literal["master", "specialist", "helper"]
AgentKind = Literal["llm_agent", "function", "a2a_remote"]
TrustZone = Literal["orchestrator", "trusted_local", "untrusted_input", "remote_untrusted"]
RuntimeType = Literal[
    "master_graph",
    "memory_graph",
    "langgraph_agent",
    "deep_agent",
    "js_sandbox",
    "remote_a2a",
]


async def register_agent(
    *,
    agent_id: str,
    name: str,
    role: AgentRole = "specialist",
    kind: AgentKind = "llm_agent",
    builtin: bool = False,
    category: str = "general",
    summary: str = "",
    avatar_style: str = "cottage_default",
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

    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT OR IGNORE INTO agents(
                    id, name, role, kind, builtin, lifecycle_status,
                    category, tags_json, capabilities_json, summary, avatar_style,
                    trust_zone, allow_shell, allow_host_fs, active_runtime_version
                ) VALUES (?, ?, ?, ?, ?, 'active', ?, ?, ?, ?, ?, ?, ?, ?, 1)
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
                    avatar_style,
                    trust_zone,
                    1 if allow_shell else 0,
                    1 if allow_host_fs else 0,
                ),
            )
            ep_row = None
            if llm_endpoint_id:
                async with conn.execute(
                    "SELECT id, default_model FROM llm_endpoints WHERE id = ?",
                    (ep_id,),
                ) as cur:
                    ep_row = await cur.fetchone()
            else:
                async with conn.execute(
                    "SELECT id, default_model FROM llm_endpoints "
                    "WHERE enabled = 1 "
                    "ORDER BY is_default_specialist DESC, is_default_master DESC LIMIT 1"
                ) as cur:
                    ep_row = await cur.fetchone()
                if ep_row is None:
                    async with conn.execute(
                        "SELECT id, default_model FROM llm_endpoints WHERE id = ?",
                        (ep_id,),
                    ) as cur:
                        ep_row = await cur.fetchone()

            resolved_ep_id = str(ep_row["id"]) if ep_row is not None else None
            resolved_model = (
                model_name
                or (
                    str(ep_row["default_model"])
                    if ep_row is not None and ep_row["default_model"]
                    else None
                )
                or cfg.default_llm_model
            )
            await conn.execute(
                """
                INSERT OR IGNORE INTO agent_runtime_configs(
                    agent_id, version, runtime_type, llm_endpoint_id, model_name
                ) VALUES (?, 1, ?, ?, ?)
                """,
                (agent_id, runtime_type, resolved_ep_id, resolved_model),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
    ensure_bot_prompt_files(agent_id, name=name, summary=summary, settings=cfg)
    return agent_id


async def list_agents(
    settings: Settings | None = None, *, include_helpers: bool = False
) -> list[dict[str, Any]]:
    """Return all non-archived agents with active runtime model info from registry.db."""
    cfg = settings or get_settings()
    sql = (
        """
        SELECT a.id, a.name, a.role, a.kind, a.category, a.summary, a.lifecycle_status,
               a.avatar_style, a.owner_user_id, a.visibility,
               rc.runtime_type, rc.llm_endpoint_id, rc.model_name
        FROM agents a
        LEFT JOIN agent_runtime_configs rc
          ON rc.agent_id = a.id AND rc.version = a.active_runtime_version
        WHERE a.lifecycle_status != 'archived'
        ORDER BY a.id ASC
        """
        if include_helpers
        else """
        SELECT a.id, a.name, a.role, a.kind, a.category, a.summary, a.lifecycle_status,
               a.avatar_style, a.owner_user_id, a.visibility,
               rc.runtime_type, rc.llm_endpoint_id, rc.model_name
        FROM agents a
        LEFT JOIN agent_runtime_configs rc
          ON rc.agent_id = a.id AND rc.version = a.active_runtime_version
        WHERE a.lifecycle_status != 'archived' AND a.role != 'helper'
        ORDER BY a.id ASC
        """
    )
    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        async with conn.execute(sql) as cur:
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


async def get_agent_runtime_config(reg_db: Path, agent_id: str) -> dict[str, Any] | None:
    """Return latest agent_runtime_configs row for agent_id, or None."""
    async with open_sqlite(reg_db) as conn:
        async with conn.execute(
            "SELECT * FROM agent_runtime_configs WHERE agent_id = ? ORDER BY version DESC LIMIT 1",
            (agent_id,),
        ) as cur:
            row = await cur.fetchone()
            return dict(row) if row is not None else None


async def update_agent_metadata(
    reg_db: Path,
    agent_id: str,
    *,
    name: str | None = None,
    summary: str | None = None,
    lifecycle_status: str | None = None,
) -> None:
    """Update agent display name, summary, or lifecycle_status."""
    sets: list[str] = ["updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')"]
    params: list[Any] = []
    if name is not None:
        sets.append("name = ?")
        params.append(name)
    if summary is not None:
        sets.append("summary = ?")
        params.append(summary)
    if lifecycle_status is not None:
        sets.append("lifecycle_status = ?")
        params.append(lifecycle_status)
    params.append(agent_id)
    async with open_sqlite(reg_db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                f"UPDATE agents SET {', '.join(sets)} WHERE id = ?",  # noqa: S608
                tuple(params),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


OOB_AGENT_IDS: frozenset[str] = frozenset(
    {
        "master",
        "memory-agent",
        "browser-agent",
        "admin-agent",
        "clock-agent",
        "soul-agent",
        "graph-minion",
        "synthesis-minion",
        "compaction-minion",
        "briefing-minion",
    }
)


def is_oob_agent(agent_id: str) -> bool:
    """Return True if agent_id is a built-in OOB agent whose name is immutable."""
    return agent_id in OOB_AGENT_IDS


async def rename_agent(
    agent_id: str,
    *,
    name: str | None = None,
    summary: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any] | None:
    """Rename an agent (and sync linked integration display_label) atomically."""
    cfg = settings or get_settings()
    reg_db = cfg.control_db_path("registry")
    if not reg_db.exists():
        return None
    async with open_sqlite(reg_db) as conn:
        async with conn.execute(
            "SELECT id, name, summary, integration_instance_id FROM agents WHERE id = ?",
            (agent_id,),
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return None

        new_name = name if name is not None else str(row["name"])
        new_summary = summary if summary is not None else str(row["summary"] or "")
        int_id = row["integration_instance_id"]

        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                UPDATE agents
                   SET name = ?,
                       summary = ?,
                       updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                 WHERE id = ?
                """,
                (new_name, new_summary, agent_id),
            )
            if name is not None and int_id:
                await conn.execute(
                    """
                    UPDATE integration_instances
                       SET display_label = ?,
                           updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                     WHERE id = ?
                    """,
                    (new_name, str(int_id)),
                )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise

    return {
        "agent_id": agent_id,
        "name": new_name,
        "summary": new_summary,
        "integration_instance_id": str(int_id) if int_id else None,
    }


async def delete_agent(reg_db: Path, agent_id: str) -> bool:
    """Delete an agent row (cascades prompt/runtime versions)."""
    async with open_sqlite(reg_db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            cur = await conn.execute("DELETE FROM agents WHERE id = ?", (agent_id,))
            deleted = cur.rowcount > 0
            await conn.execute("COMMIT;")
            return deleted
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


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
        async with conn.execute("SELECT * FROM llm_endpoints WHERE id = ?", (endpoint_id,)) as cur:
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
    """Return active/pending integration_instances joined with their 1:1 specialist agent."""
    cfg = settings or get_settings()
    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        async with conn.execute(
            """
            SELECT
                i.*,
                a.id AS agent_id,
                COALESCE(a.lifecycle_status, i.connection_status) AS status
            FROM integration_instances i
            LEFT JOIN agents a
                ON a.integration_instance_id = i.id
                AND a.lifecycle_status != 'archived'
            WHERE i.connection_status != 'disconnected'
            ORDER BY i.created_at DESC
            """
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def update_integration_config(
    integration_id: str,
    *,
    display_label: str | None = None,
    endpoint_config_json: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any] | None:
    """Update display_label and/or endpoint_config_json for an existing integration."""
    cfg = settings or get_settings()
    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        async with conn.execute(
            "SELECT * FROM integration_instances "
            "WHERE id = ? AND connection_status != 'disconnected'",
            (integration_id,),
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return None
        new_label = (
            display_label.strip() if display_label is not None else str(row["display_label"])
        )
        new_cfg = (
            endpoint_config_json
            if endpoint_config_json is not None
            else str(row["endpoint_config_json"])
        )
        await conn.execute(
            """
            UPDATE integration_instances
            SET display_label = ?, endpoint_config_json = ?, updated_at = datetime('now')
            WHERE id = ?
            """,
            (new_label, new_cfg, integration_id),
        )
        if display_label is not None:
            await conn.execute(
                """
                UPDATE agents
                SET name = ?, updated_at = datetime('now')
                WHERE integration_instance_id = ? AND lifecycle_status != 'archived'
                """,
                (new_label, integration_id),
            )
        await conn.commit()
    rows = await list_integrations(cfg)
    return next((r for r in rows if r["id"] == integration_id), None)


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
            WHERE role = 'specialist' AND category != 'minion' AND lifecycle_status != 'archived'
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
        async with conn.execute("SELECT * FROM llm_endpoints WHERE id = ?", (endpoint_id,)) as cur:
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
                """
                SELECT p.tool_name, p.enabled, p.requires_approval, p.quarantined,
                       p.harvest_enabled, t.permission_class
                FROM agent_tool_permissions p
                LEFT JOIN integration_tools t
                  ON t.tool_name = p.tool_name
                 AND t.manifest_id = (
                     SELECT id FROM integration_manifests
                     WHERE integration_instance_id = ?
                     ORDER BY manifest_version DESC LIMIT 1
                 )
                WHERE p.agent_id = ?
                ORDER BY p.tool_name
                """,
                (int_id, agent_id),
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


def _row_to_helper_dict(row: Any) -> dict[str, Any]:
    raw_schema = row["input_schema_json"]
    try:
        schema = json.loads(raw_schema) if raw_schema else {"type": "object", "properties": {}}
    except json.JSONDecodeError:
        schema = {"type": "object", "properties": {}}
    return {
        "id": str(row["id"]),
        "name": str(row["name"]),
        "summary": str(row["summary"] or ""),
        "builtin": bool(row["builtin"]),
        "lifecycle_status": str(row["lifecycle_status"]),
        "code_source": str(row["code_source"] or ""),
        "input_schema": schema,
        "updated_at": str(row["updated_at"]),
    }


async def upsert_helper(
    *,
    helper_id: str,
    name: str,
    summary: str,
    code_source: str,
    input_schema: dict[str, Any] | None = None,
    builtin: bool = False,
    ignore_existing: bool = False,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Create or update a deterministic JS helper (kind='function', runtime_type='js_sandbox')."""
    cfg = settings or get_settings()
    schema_json = json.dumps(input_schema or {"type": "object", "properties": {}})

    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            async with conn.execute(
                "SELECT id, builtin, active_runtime_version FROM agents WHERE id = ?",
                (helper_id,),
            ) as cur:
                existing = await cur.fetchone()

            if existing is not None and ignore_existing:
                await conn.execute("COMMIT;")
            elif existing is None:
                await conn.execute(
                    """
                    INSERT INTO agents(
                        id, name, role, kind, builtin, shared_helper, lifecycle_status,
                        category, tags_json, capabilities_json, summary,
                        avatar_style, trust_zone, allow_shell, allow_host_fs, active_runtime_version
                    ) VALUES (?, ?, 'helper', 'function', ?, 1, 'active',
                              'helper', '["helper","js"]', '["deterministic_js"]', ?,
                              'tool_shed', 'trusted_local', 0, 0, 1)
                    """,
                    (helper_id, name, 1 if builtin else 0, summary),
                )
                await conn.execute(
                    """
                    INSERT INTO agent_runtime_configs(
                        agent_id, version, runtime_type, code_source, input_schema_json,
                        task_timeout_sec, max_iterations
                    ) VALUES (?, 1, 'js_sandbox', ?, ?, 5, 1)
                    """,
                    (helper_id, code_source, schema_json),
                )
                await conn.execute("COMMIT;")
            else:
                ver = int(existing["active_runtime_version"])
                await conn.execute(
                    """
                    UPDATE agents
                    SET name = ?, summary = ?, lifecycle_status = 'active',
                        updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                    WHERE id = ?
                    """,
                    (name, summary, helper_id),
                )
                await conn.execute(
                    """
                    UPDATE agent_runtime_configs
                    SET code_source = ?, input_schema_json = ?
                    WHERE agent_id = ? AND version = ?
                    """,
                    (code_source, schema_json, helper_id, ver),
                )
                await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise

    helper = await get_helper(helper_id, settings=cfg)
    assert helper is not None  # noqa: S101
    return helper


async def list_helpers(settings: Settings | None = None) -> list[dict[str, Any]]:
    """Return all active deterministic JS helpers from registry.db."""
    cfg = settings or get_settings()
    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        async with conn.execute(
            """
            SELECT a.id, a.name, a.summary, a.builtin, a.lifecycle_status, a.updated_at,
                   rc.code_source, rc.input_schema_json
            FROM agents a
            JOIN agent_runtime_configs rc
              ON rc.agent_id = a.id AND rc.version = a.active_runtime_version
            WHERE a.kind = 'function' AND a.lifecycle_status != 'archived'
            ORDER BY a.builtin DESC, a.id ASC
            """
        ) as cur:
            return [_row_to_helper_dict(r) for r in await cur.fetchall()]


async def get_helper(helper_id: str, settings: Settings | None = None) -> dict[str, Any] | None:
    """Return a single active deterministic JS helper or None."""
    cfg = settings or get_settings()
    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        async with conn.execute(
            """
            SELECT a.id, a.name, a.summary, a.builtin, a.lifecycle_status, a.updated_at,
                   rc.code_source, rc.input_schema_json
            FROM agents a
            JOIN agent_runtime_configs rc
              ON rc.agent_id = a.id AND rc.version = a.active_runtime_version
            WHERE a.id = ? AND a.kind = 'function' AND a.lifecycle_status != 'archived'
            """,
            (helper_id,),
        ) as cur:
            row = await cur.fetchone()
    return _row_to_helper_dict(row) if row is not None else None


async def delete_helper(helper_id: str, settings: Settings | None = None) -> bool:
    """Archive a custom JS helper; raises PermissionError for built-in helpers."""
    cfg = settings or get_settings()
    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            async with conn.execute(
                "SELECT builtin FROM agents WHERE id = ? AND kind = 'function' "
                "AND lifecycle_status != 'archived'",
                (helper_id,),
            ) as cur:
                row = await cur.fetchone()
            if row is None:
                await conn.execute("ROLLBACK;")
                return False
            if int(row["builtin"]) == 1:
                await conn.execute("ROLLBACK;")
                raise PermissionError(f"Built-in helper '{helper_id}' cannot be deleted.")
            await conn.execute(
                """
                UPDATE agents
                SET lifecycle_status = 'archived',
                    updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                WHERE id = ?
                """,
                (helper_id,),
            )
            await conn.execute("COMMIT;")
            return True
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def list_all_mcp_tools(settings: Settings | None = None) -> list[dict[str, Any]]:
    """Return all discovered MCP/integration tools across active & pending agents."""
    cfg = settings or get_settings()
    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        async with conn.execute(
            """
            SELECT
                p.agent_id,
                a.name AS agent_name,
                COALESCE(ii.display_label, a.name) AS integration_label,
                COALESCE(ii.provider_id, 'mcp') AS provider_id,
                p.tool_id,
                p.tool_name,
                COALESCE(it.description, '') AS description,
                COALESCE(it.permission_class, 'read') AS permission_class,
                p.enabled,
                p.requires_approval,
                p.quarantined
            FROM agent_tool_permissions p
            JOIN agents a ON a.id = p.agent_id
            LEFT JOIN integration_instances ii ON ii.id = a.integration_instance_id
            LEFT JOIN integration_tools it ON it.id = p.tool_id
            WHERE a.lifecycle_status != 'archived'
            ORDER BY integration_label, p.tool_name
            """
        ) as cur:
            rows = [dict(r) for r in await cur.fetchall()]
    for r in rows:
        r["enabled"] = bool(r["enabled"])
        r["requires_approval"] = bool(r["requires_approval"])
        r["quarantined"] = bool(r["quarantined"])
    return rows


async def update_mcp_tool_permission(
    agent_id: str,
    tool_name: str,
    *,
    enabled: bool | None = None,
    requires_approval: bool | None = None,
    settings: Settings | None = None,
) -> dict[str, Any] | None:
    """Toggle enabled / requires_approval on a discovered MCP tool."""
    cfg = settings or get_settings()
    async with open_sqlite(cfg.control_db_path("registry")) as conn:
        async with conn.execute(
            "SELECT agent_id, tool_name, enabled, requires_approval, quarantined "
            "FROM agent_tool_permissions WHERE agent_id = ? AND tool_name = ?",
            (agent_id, tool_name),
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return None
        next_enabled = int(enabled) if enabled is not None else int(row["enabled"])
        next_apr = (
            int(requires_approval)
            if requires_approval is not None
            else int(row["requires_approval"])
        )
        await conn.execute(
            "UPDATE agent_tool_permissions SET enabled = ?, requires_approval = ? "
            "WHERE agent_id = ? AND tool_name = ?",
            (next_enabled, next_apr, agent_id, tool_name),
        )
        await conn.commit()
    return {
        "agent_id": agent_id,
        "tool_name": tool_name,
        "enabled": bool(next_enabled),
        "requires_approval": bool(next_apr),
        "quarantined": bool(row["quarantined"]),
    }
