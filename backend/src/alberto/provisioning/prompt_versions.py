"""3-Layer Prompt Versioning, Diffing, Layer-3 Preservation & 1-Click Rollback (P1-03)."""

from __future__ import annotations

import difflib
from pathlib import Path
from typing import Any

from alberto.core.db import open_sqlite


async def list_prompt_versions(registry_db: Path, agent_id: str) -> list[dict[str, Any]]:
    async with open_sqlite(registry_db) as conn:
        async with conn.execute(
            "SELECT * FROM agent_prompt_versions WHERE agent_id = ? ORDER BY version DESC",
            (agent_id,),
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


def diff_prompt_text(old_text: str, new_text: str) -> str:
    return "".join(
        difflib.unified_diff(
            old_text.splitlines(keepends=True),
            new_text.splitlines(keepends=True),
            fromfile="previous",
            tofile="proposed",
        )
    )


async def save_prompt_version(
    registry_db: Path,
    *,
    agent_id: str,
    layer2_specialist_text: str | None = None,
    layer3_user_text: str | None = None,
    origin: str = "user_edited",
) -> dict[str, Any]:
    """Create a new active prompt version preserving Layer 3 when only Layer 2 changes."""
    async with open_sqlite(registry_db) as conn:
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

    return {
        "agent_id": agent_id,
        "version": new_ver,
        "origin": origin,
        "layer2_diff": diff_prompt_text(prev_l2, new_l2),
        "layer3_preserved": new_l3 == prev_l3,
    }


async def rollback_prompt_version(
    registry_db: Path, *, agent_id: str, target_version: int
) -> dict[str, Any]:
    """1-click prompt rollback creating a fresh 'rollback' version from target_version."""
    async with open_sqlite(registry_db) as conn:
        async with conn.execute(
            "SELECT layer2_specialist_text, layer3_user_text "
            "FROM agent_prompt_versions WHERE agent_id = ? AND version = ?",
            (agent_id, target_version),
        ) as cur:
            row = await cur.fetchone()
    if row is None:
        raise KeyError(f"Prompt version v{target_version} not found for '{agent_id}'")
    return await save_prompt_version(
        registry_db,
        agent_id=agent_id,
        layer2_specialist_text=str(row["layer2_specialist_text"]),
        layer3_user_text=str(row["layer3_user_text"]),
        origin="rollback",
    )
