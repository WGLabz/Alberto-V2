"""Built-in OOB browser-agent registration (untrusted_input, HITL-gated submits) (P2-09)."""

from __future__ import annotations

import json

from alberto.core.config import Settings, get_settings
from alberto.core.db import open_sqlite

BROWSER_AGENT_ID = "browser-agent"
BROWSER_HITL_TOOLS = frozenset({"submit_form", "upload_file", "download_file"})


async def seed_builtin_browser_agent(settings: Settings | None = None) -> str:
    """Register OOB browser-agent in registry.db with strict untrusted_input isolation."""
    cfg = settings or get_settings()
    reg_db = cfg.control_db_path("registry")
    async with open_sqlite(reg_db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT OR IGNORE INTO agents(
                    id, name, role, kind, builtin, lifecycle_status,
                    category, tags_json, capabilities_json, summary,
                    trust_zone, allow_shell, allow_host_fs, active_runtime_version
                ) VALUES (
                    ?, 'Browser Agent', 'specialist', 'llm_agent', 1, 'active',
                    'research', ?, ?,
                    'Headless Playwright specialist with SSRF blocking and isolated profile.',
                    'untrusted_input', 0, 0, 1
                )
                """,
                (
                    BROWSER_AGENT_ID,
                    json.dumps(["browser", "web", "playwright"]),
                    json.dumps(["navigate_and_snapshot", "submit_form", "clear_browser_session"]),
                ),
            )
            async with conn.execute(
                "SELECT 1 FROM llm_endpoints WHERE id = ?",
                (cfg.default_llm_endpoint_id,),
            ) as cur:
                has_ep = await cur.fetchone() is not None
            await conn.execute(
                """
                INSERT OR IGNORE INTO agent_runtime_configs(
                    agent_id, version, runtime_type, llm_endpoint_id, model_name
                ) VALUES (?, 1, 'langgraph_agent', ?, ?)
                """,
                (
                    BROWSER_AGENT_ID,
                    cfg.default_llm_endpoint_id if has_ep else None,
                    cfg.default_llm_model,
                ),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
    return BROWSER_AGENT_ID
