"""10-Step Integration Schema Drift Pipeline (P2-01)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from alberto.core.config import Settings, get_settings
from alberto.core.db import open_sqlite
from alberto.models.domain.mcp import DiscoveredMCPTool
from alberto.provisioning.prompts import (
    classify_tool_permission,
    compute_manifest_schema_hash,
)
from alberto.provisioning.service import deterministic_template_proposal


@dataclass(frozen=True)
class DriftReconcileResult:
    drifted: bool
    previous_version: int
    new_version: int
    added_tools: tuple[str, ...]
    removed_tools: tuple[str, ...]
    changed_tools: tuple[str, ...]
    quarantined_tools: tuple[str, ...]
    proposed_prompt_version: int | None
    invalidated_approvals: int


class IntegrationDriftService:
    """Detects upstream MCP/OpenAPI tool drift, quarantines risky additions & invalidates HITL."""

    def __init__(self, registry_db: Path, automation_db: Path) -> None:
        self._registry_db = registry_db
        self._automation_db = automation_db

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> IntegrationDriftService:
        cfg = settings or get_settings()
        return cls(
            registry_db=cfg.control_db_path("registry"),
            automation_db=cfg.control_db_path("automation"),
        )

    async def reconcile_drift(
        self,
        *,
        integration_instance_id: str,
        discovered_tools: Sequence[DiscoveredMCPTool],
    ) -> DriftReconcileResult:
        """Run the 10-step manifest drift pipeline atomically."""
        sorted_tools = sorted(discovered_tools, key=lambda t: t.tool_name)
        classes = {t.tool_name: classify_tool_permission(t) for t in sorted_tools}
        new_hash = compute_manifest_schema_hash(sorted_tools, classes)

        async with open_sqlite(self._registry_db) as conn:
            async with conn.execute(
                "SELECT id, display_label, active_manifest_version FROM integration_instances "
                "WHERE id = ?",
                (integration_instance_id,),
            ) as cur:
                inst = await cur.fetchone()
            if inst is None:
                raise KeyError(f"Integration instance not found: {integration_instance_id}")

            prev_ver = int(inst["active_manifest_version"])
            display_label = str(inst["display_label"])

            async with conn.execute(
                "SELECT id, schema_hash FROM integration_manifests "
                "WHERE integration_instance_id = ? AND manifest_version = ?",
                (integration_instance_id, prev_ver),
            ) as cur:
                prev_manifest = await cur.fetchone()

            if prev_manifest is not None and str(prev_manifest["schema_hash"]) == new_hash:
                return DriftReconcileResult(
                    drifted=False,
                    previous_version=prev_ver,
                    new_version=prev_ver,
                    added_tools=(),
                    removed_tools=(),
                    changed_tools=(),
                    quarantined_tools=(),
                    proposed_prompt_version=None,
                    invalidated_approvals=0,
                )

            prev_tools: dict[str, str] = {}
            if prev_manifest is not None:
                async with conn.execute(
                    "SELECT tool_name, input_schema_json FROM integration_tools "
                    "WHERE manifest_id = ?",
                    (prev_manifest["id"],),
                ) as cur:
                    for r in await cur.fetchall():
                        prev_tools[str(r["tool_name"])] = str(r["input_schema_json"])

            new_tools_map = {t.tool_name: json.dumps(t.input_schema) for t in sorted_tools}
            added = tuple(sorted(set(new_tools_map) - set(prev_tools)))
            removed = tuple(sorted(set(prev_tools) - set(new_tools_map)))
            changed = tuple(
                sorted(
                    name
                    for name in (set(new_tools_map) & set(prev_tools))
                    if new_tools_map[name] != prev_tools[name]
                )
            )
            new_ver = prev_ver + 1
            quarantined: list[str] = []
            proposed_prompt_ver: int | None = None
            linked_agent_id: str | None = None

            await conn.execute("BEGIN IMMEDIATE;")
            try:
                mcur = await conn.execute(
                    """
                    INSERT INTO integration_manifests(
                        integration_instance_id, manifest_version, schema_hash, capabilities_json
                    ) VALUES (?, ?, ?, ?)
                    """,
                    (
                        integration_instance_id,
                        new_ver,
                        new_hash,
                        json.dumps([t.tool_name for t in sorted_tools]),
                    ),
                )
                new_manifest_id = int(mcur.lastrowid or 0)

                new_tool_ids: dict[str, int] = {}
                for tool in sorted_tools:
                    tcur = await conn.execute(
                        """
                        INSERT INTO integration_tools(
                            manifest_id, tool_name, description, input_schema_json,
                            permission_class
                        ) VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            new_manifest_id,
                            tool.tool_name,
                            tool.description,
                            json.dumps(tool.input_schema),
                            classes[tool.tool_name],
                        ),
                    )
                    new_tool_ids[tool.tool_name] = int(tcur.lastrowid or 0)

                await conn.execute(
                    """
                    UPDATE integration_instances
                    SET active_manifest_version = ?,
                        updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                    WHERE id = ?
                    """,
                    (new_ver, integration_instance_id),
                )

                # Update linked specialist's tool permissions & stage non-destructive L2 draft
                async with conn.execute(
                    "SELECT id FROM agents "
                    "WHERE integration_instance_id = ? AND lifecycle_status != 'archived'",
                    (integration_instance_id,),
                ) as cur:
                    arow = await cur.fetchone()

                if arow is not None:
                    linked_agent_id = str(arow["id"])
                    async with conn.execute(
                        "SELECT tool_name, enabled, requires_approval "
                        "FROM agent_tool_permissions WHERE agent_id = ?",
                        (linked_agent_id,),
                    ) as cur:
                        prev_perms = {
                            str(r["tool_name"]): (int(r["enabled"]), int(r["requires_approval"]))
                            for r in await cur.fetchall()
                        }

                    for tool in sorted_tools:
                        tname = tool.tool_name
                        pclass = classes[tname]
                        if tname in added and pclass in ("write", "destructive"):
                            # Hard quarantine on newly discovered write/destructive tools!
                            enabled_i, req_i, quar_i = 0, 1, 1
                            quarantined.append(tname)
                        elif tname in prev_perms:
                            enabled_i, req_i = prev_perms[tname]
                            quar_i = 0
                        else:
                            enabled_i = 1
                            req_i = 0 if pclass == "read" else 1
                            quar_i = 0

                        await conn.execute(
                            """
                            INSERT INTO agent_tool_permissions(
                                agent_id, tool_id, tool_name, enabled,
                                requires_approval, quarantined
                            ) VALUES (?, ?, ?, ?, ?, ?)
                            """,
                            (
                                linked_agent_id,
                                new_tool_ids[tname],
                                tname,
                                enabled_i,
                                req_i,
                                quar_i,
                            ),
                        )

                    # Stage non-destructive Layer 2 'proposed' draft preserving Layer 3 untouched!
                    async with conn.execute(
                        "SELECT version, layer3_user_text FROM agent_prompt_versions "
                        "WHERE agent_id = ? ORDER BY version DESC LIMIT 1",
                        (linked_agent_id,),
                    ) as cur:
                        last_p = await cur.fetchone()
                    next_pver = (int(last_p["version"]) if last_p is not None else 0) + 1
                    preserved_l3 = str(last_p["layer3_user_text"]) if last_p is not None else ""
                    proposal = deterministic_template_proposal(
                        display_label=display_label,
                        tools=sorted_tools,
                        classes=classes,
                    )
                    await conn.execute(
                        """
                        INSERT INTO agent_prompt_versions(
                            agent_id, version, manifest_version, origin, status,
                            layer2_specialist_text, layer3_user_text, is_user_modified
                        ) VALUES (?, ?, ?, 'master_regenerated', 'proposed', ?, ?, ?)
                        """,
                        (
                            linked_agent_id,
                            next_pver,
                            new_ver,
                            proposal.layer2_specialist_text,
                            preserved_l3,
                            1 if preserved_l3 else 0,
                        ),
                    )
                    proposed_prompt_ver = next_pver

                await conn.execute("COMMIT;")
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise

        # Step 10: Invalidate stale pending HITL approvals for changed/removed tools
        invalidated = 0
        affected_tools = set(removed) | set(changed)
        if linked_agent_id is not None and affected_tools:
            placeholders = ",".join("?" for _ in affected_tools)
            async with open_sqlite(self._automation_db) as aconn:
                await aconn.execute("BEGIN IMMEDIATE;")
                try:
                    cur = await aconn.execute(
                        f"""
                        UPDATE approvals
                        SET status = 'schema_changed',
                            resolved_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                        WHERE agent_id = ?
                          AND status = 'pending'
                          AND COALESCE(manifest_version, 0) < ?
                          AND tool_name IN ({placeholders})
                        """,  # noqa: S608
                        (linked_agent_id, new_ver, *sorted(affected_tools)),
                    )
                    invalidated = cur.rowcount
                    await aconn.execute("COMMIT;")
                except Exception:
                    if aconn.in_transaction:
                        await aconn.execute("ROLLBACK;")
                    raise

        return DriftReconcileResult(
            drifted=True,
            previous_version=prev_ver,
            new_version=new_ver,
            added_tools=added,
            removed_tools=removed,
            changed_tools=changed,
            quarantined_tools=tuple(quarantined),
            proposed_prompt_version=proposed_prompt_ver,
            invalidated_approvals=invalidated,
        )
