"""SQLite store for atomic multi-table provisioning & drift transactions in registry.db."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from alberto.core.db import open_sqlite
from alberto.models.domain.mcp import DiscoveredMCPTool
from alberto.models.llm.provisioning import (
    ProposedAgentConfig,
    ProposedToolPolicy,
    ToolPermissionClass,
)


async def stage_mcp_integration_atomic(
    reg_db: Path,
    *,
    integration_instance_id: str,
    provider_id: str,
    display_label: str,
    integration_type: str,
    endpoint_cfg_json: str,
    schema_hash: str,
    discovered: Sequence[DiscoveredMCPTool],
    classes: dict[str, ToolPermissionClass],
    clamped: ProposedAgentConfig,
    policy_by_name: dict[str, ProposedToolPolicy],
    agent_id: str,
    trust_zone: str,
    llm_endpoint_id: str | None,
    model_name: str | None,
    auth_method: str = "none",
    owner_user_id: str | None = None,
    visibility: str = "shared",
) -> int:
    """Atomically stage integration, v1 manifest, tools, agent, prompt, runtime & permissions."""
    async with open_sqlite(reg_db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT INTO integration_instances(
                    id, provider_id, display_label, integration_type,
                    auth_method, endpoint_config_json, connection_status,
                    active_manifest_version, owner_user_id, visibility
                ) VALUES (?, ?, ?, ?, ?, ?, 'healthy', 1, ?, ?)
                """,
                (
                    integration_instance_id,
                    provider_id,
                    display_label,
                    integration_type,
                    auth_method,
                    endpoint_cfg_json,
                    owner_user_id,
                    visibility,
                ),
            )

            cur = await conn.execute(
                """
                INSERT INTO integration_manifests(
                    integration_instance_id, manifest_version, schema_hash, capabilities_json
                ) VALUES (?, 1, ?, ?)
                """,
                (integration_instance_id, schema_hash, json.dumps(clamped.capabilities)),
            )
            manifest_id = int(cur.lastrowid or 0)

            tool_ids: dict[str, int] = {}
            for tool in discovered:
                ann_json = json.dumps(
                    {
                        "read_only_hint": tool.read_only_hint,
                        "destructive_hint": tool.destructive_hint,
                        "idempotent_hint": tool.idempotent_hint,
                    }
                )
                tcur = await conn.execute(
                    """
                    INSERT INTO integration_tools(
                        manifest_id, tool_name, description, input_schema_json,
                        mcp_annotations_json, permission_class
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        manifest_id,
                        tool.tool_name,
                        tool.description,
                        json.dumps(tool.input_schema),
                        ann_json,
                        classes[tool.tool_name],
                    ),
                )
                tool_ids[tool.tool_name] = int(tcur.lastrowid or 0)

            await conn.execute(
                """
                INSERT INTO agents(
                    id, name, role, kind, integration_instance_id,
                    lifecycle_status, category, tags_json, capabilities_json,
                    summary, trust_zone, allow_shell, allow_host_fs,
                    active_prompt_version, active_runtime_version,
                    owner_user_id, visibility
                ) VALUES (
                    ?, ?, 'specialist', 'llm_agent', ?,
                    'pending_review', ?, ?, ?,
                    ?, ?, 0, 0,
                    1, 1,
                    ?, ?
                )
                """,
                (
                    agent_id,
                    clamped.name,
                    integration_instance_id,
                    clamped.category,
                    json.dumps(clamped.tags),
                    json.dumps(clamped.capabilities),
                    clamped.summary,
                    trust_zone,
                    owner_user_id,
                    visibility,
                ),
            )

            await conn.execute(
                """
                INSERT INTO agent_prompt_versions(
                    agent_id, version, manifest_version, origin, status,
                    layer2_specialist_text, layer3_user_text, is_user_modified
                ) VALUES (?, 1, 1, 'master_generated', 'proposed', ?, '', 0)
                """,
                (agent_id, clamped.layer2_specialist_text),
            )

            await conn.execute(
                """
                INSERT INTO agent_runtime_configs(
                    agent_id, version, runtime_type, llm_endpoint_id, model_name
                ) VALUES (?, 1, 'langgraph_agent', ?, ?)
                """,
                (agent_id, llm_endpoint_id, model_name),
            )

            for tool_name, tool_id in tool_ids.items():
                pol = policy_by_name[tool_name]
                await conn.execute(
                    """
                    INSERT INTO agent_tool_permissions(
                        agent_id, tool_id, tool_name, enabled, requires_approval, quarantined
                    ) VALUES (?, ?, ?, ?, ?, 0)
                    """,
                    (
                        agent_id,
                        tool_id,
                        tool_name,
                        1 if pol.enabled else 0,
                        1 if pol.requires_approval else 0,
                    ),
                )

            await conn.execute("COMMIT;")
            return manifest_id
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def activate_agent_atomic(reg_db: Path, agent_id: str) -> None:
    """Promote pending_review agent and its active prompt version to 'active'."""
    async with open_sqlite(reg_db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            async with conn.execute(
                "SELECT active_prompt_version FROM agents WHERE id = ?", (agent_id,)
            ) as cur:
                row = await cur.fetchone()
            if row is None:
                raise KeyError(f"Agent not found: {agent_id}")
            prompt_ver = row["active_prompt_version"]
            await conn.execute(
                """
                UPDATE agents
                SET lifecycle_status = 'active',
                    updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                WHERE id = ?
                """,
                (agent_id,),
            )
            if prompt_ver is not None:
                await conn.execute(
                    """
                    UPDATE agent_prompt_versions
                    SET status = 'active'
                    WHERE agent_id = ? AND version = ?
                    """,
                    (agent_id, prompt_ver),
                )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def disconnect_integration_atomic(
    reg_db: Path, integration_instance_id: str
) -> str | None:
    """Mark integration disconnected and its linked specialist 'detached'; returns agent_id."""
    async with open_sqlite(reg_db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                UPDATE integration_instances
                SET connection_status = 'disconnected',
                    updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                WHERE id = ?
                """,
                (integration_instance_id,),
            )
            async with conn.execute(
                """
                SELECT id FROM agents
                WHERE integration_instance_id = ? AND lifecycle_status != 'archived'
                """,
                (integration_instance_id,),
            ) as cur:
                row = await cur.fetchone()
            detached_agent_id = str(row["id"]) if row is not None else None
            if detached_agent_id is not None:
                await conn.execute(
                    """
                    UPDATE agents
                    SET lifecycle_status = 'detached',
                        updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                    WHERE id = ?
                    """,
                    (detached_agent_id,),
                )
            await conn.execute("COMMIT;")
            return detached_agent_id
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def reconcile_manifest_drift_atomic(
    reg_db: Path,
    *,
    integration_instance_id: str,
    sorted_tools: Sequence[DiscoveredMCPTool],
    classes: dict[str, ToolPermissionClass],
    new_hash: str,
    proposal_builder: Callable[[str], str],
) -> dict[str, Any]:
    """Atomically diff vN -> vN+1 manifest, quarantine risky additions & stage Layer 2 draft."""
    async with open_sqlite(reg_db) as conn:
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
            return {
                "drifted": False,
                "previous_version": prev_ver,
                "new_version": prev_ver,
                "added": (),
                "removed": (),
                "changed": (),
                "changed_details": (),
                "added_details": (),
                "quarantined": (),
                "proposed_prompt_version": None,
                "linked_agent_id": None,
            }

        prev_tools: dict[str, dict[str, Any]] = {}
        if prev_manifest is not None:
            async with conn.execute(
                "SELECT tool_name, input_schema_json, mcp_annotations_json, permission_class "
                "FROM integration_tools WHERE manifest_id = ?",
                (prev_manifest["id"],),
            ) as cur:
                for r in await cur.fetchall():
                    raw_ann = r["mcp_annotations_json"]
                    try:
                        parsed_ann = json.loads(str(raw_ann)) if raw_ann else {}
                    except ValueError:
                        parsed_ann = {}
                    prev_tools[str(r["tool_name"])] = {
                        "schema_json": str(r["input_schema_json"]),
                        "annotations": parsed_ann if isinstance(parsed_ann, dict) else {},
                        "permission_class": str(r["permission_class"]),
                    }

        new_tools_map: dict[str, dict[str, Any]] = {}
        for t in sorted_tools:
            new_ann = {
                "read_only_hint": t.read_only_hint,
                "destructive_hint": t.destructive_hint,
                "idempotent_hint": t.idempotent_hint,
            }
            new_tools_map[t.tool_name] = {
                "schema_json": json.dumps(t.input_schema),
                "annotations": new_ann,
                "permission_class": classes[t.tool_name],
            }

        added = tuple(sorted(set(new_tools_map) - set(prev_tools)))
        removed = tuple(sorted(set(prev_tools) - set(new_tools_map)))

        changed_list: list[str] = []
        changed_meta: dict[str, dict[str, Any]] = {}
        for name in sorted(set(new_tools_map) & set(prev_tools)):
            old_t = prev_tools[name]
            new_t = new_tools_map[name]
            reasons: list[str] = []
            if new_t["schema_json"] != old_t["schema_json"]:
                reasons.append("schema")
            if new_t["permission_class"] != old_t["permission_class"]:
                reasons.append("permission")
            if new_t["annotations"] != old_t["annotations"]:
                reasons.append("annotations")
            if reasons:
                changed_list.append(name)
                changed_meta[name] = {
                    "tool_name": name,
                    "changes": reasons,
                    "prev_class": old_t["permission_class"],
                    "new_class": new_t["permission_class"],
                    "prev_annotations": old_t["annotations"],
                    "new_annotations": new_t["annotations"],
                }
        changed = tuple(changed_list)
        new_ver = prev_ver + 1
        quarantined: list[str] = []
        proposed_prompt_ver: int | None = None
        linked_agent_id: str | None = None
        changed_details: list[dict[str, Any]] = []
        added_details: list[dict[str, Any]] = []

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
                ann_json = json.dumps(new_tools_map[tool.tool_name]["annotations"])
                tcur = await conn.execute(
                    """
                    INSERT INTO integration_tools(
                        manifest_id, tool_name, description, input_schema_json,
                        mcp_annotations_json, permission_class
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        new_manifest_id,
                        tool.tool_name,
                        tool.description,
                        json.dumps(tool.input_schema),
                        ann_json,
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

                # Replace superseded manifest permissions so Tool Shed never shows duplicates
                await conn.execute(
                    "DELETE FROM agent_tool_permissions WHERE agent_id = ?",
                    (linked_agent_id,),
                )

                for tool in sorted_tools:
                    tname = tool.tool_name
                    pclass = classes[tname]
                    prev_req: bool | None = None
                    if tname in added and pclass in ("write", "destructive"):
                        enabled_i, req_i, quar_i = 0, 1, 1
                        quarantined.append(tname)
                    elif tname in prev_perms:
                        enabled_i, req_i = prev_perms[tname]
                        prev_req = bool(req_i)
                        quar_i = 0
                        prev_cls = prev_tools.get(tname, {}).get("permission_class")
                        # Auto-update HITL on explicit upstream safety class transitions
                        if prev_cls != "read" and pclass == "read" and tool.read_only_hint is True:
                            req_i = 0
                        elif prev_cls == "read" and pclass in ("write", "destructive"):
                            req_i = 1
                    else:
                        enabled_i = 1
                        req_i = 0 if pclass == "read" else 1
                        quar_i = 0

                    if tname in added:
                        added_details.append(
                            {
                                "tool_name": tname,
                                "permission_class": pclass,
                                "quarantined": bool(quar_i),
                                "requires_approval": bool(req_i),
                            }
                        )
                    if tname in changed_meta:
                        changed_details.append(
                            {
                                **changed_meta[tname],
                                "prev_requires_approval": prev_req,
                                "new_requires_approval": bool(req_i),
                            }
                        )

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

                async with conn.execute(
                    "SELECT version, layer3_user_text FROM agent_prompt_versions "
                    "WHERE agent_id = ? ORDER BY version DESC LIMIT 1",
                    (linked_agent_id,),
                ) as cur:
                    last_p = await cur.fetchone()
                next_pver = (int(last_p["version"]) if last_p is not None else 0) + 1
                preserved_l3 = str(last_p["layer3_user_text"]) if last_p is not None else ""
                layer2_text = proposal_builder(display_label)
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
                        layer2_text,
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

    return {
        "drifted": True,
        "previous_version": prev_ver,
        "new_version": new_ver,
        "added": added,
        "removed": removed,
        "changed": changed,
        "changed_details": tuple(changed_details),
        "added_details": tuple(added_details),
        "quarantined": tuple(quarantined),
        "proposed_prompt_version": proposed_prompt_ver,
        "linked_agent_id": linked_agent_id,
    }
