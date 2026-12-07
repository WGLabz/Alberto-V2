"""3-Layer Prompt Versioning, Diffing, Layer-3 Preservation & 1-Click Rollback (P1-03)."""

from __future__ import annotations

import difflib
from pathlib import Path
from typing import Any

from alberto.stores.registry import (
    get_prompt_version_texts,
    list_prompt_version_rows,
    save_prompt_version_atomic,
)


async def list_prompt_versions(registry_db: Path, agent_id: str) -> list[dict[str, Any]]:
    return await list_prompt_version_rows(registry_db, agent_id)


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
    new_ver, prev_l2, new_l2, prev_l3, new_l3 = await save_prompt_version_atomic(
        registry_db,
        agent_id=agent_id,
        layer2_specialist_text=layer2_specialist_text,
        layer3_user_text=layer3_user_text,
        origin=origin,
    )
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
    texts = await get_prompt_version_texts(
        registry_db, agent_id=agent_id, target_version=target_version
    )
    if texts is None:
        raise KeyError(f"Prompt version v{target_version} not found for '{agent_id}'")
    return await save_prompt_version(
        registry_db,
        agent_id=agent_id,
        layer2_specialist_text=texts[0],
        layer3_user_text=texts[1],
        origin="rollback",
    )
