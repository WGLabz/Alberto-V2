"""10-Step Integration Schema Drift Pipeline (P2-01)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from typing import Any

from alberto.core.config import Settings, get_settings
from alberto.models.domain.mcp import DiscoveredMCPTool
from alberto.provisioning.prompts import (
    classify_tool_permission,
    compute_manifest_schema_hash,
)
from alberto.provisioning.service import deterministic_template_proposal
from alberto.stores.automation import invalidate_stale_approvals_for_tools
from alberto.stores.provisioning import reconcile_manifest_drift_atomic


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
    changed_details: tuple[dict[str, Any], ...] = ()
    added_details: tuple[dict[str, Any], ...] = ()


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

        res = await reconcile_manifest_drift_atomic(
            self._registry_db,
            integration_instance_id=integration_instance_id,
            sorted_tools=sorted_tools,
            classes=classes,
            new_hash=new_hash,
            proposal_builder=lambda label: deterministic_template_proposal(
                display_label=label,
                tools=sorted_tools,
                classes=classes,
            ).layer2_specialist_text,
        )

        if not res["drifted"]:
            return DriftReconcileResult(
                drifted=False,
                previous_version=int(res["previous_version"]),
                new_version=int(res["new_version"]),
                added_tools=(),
                removed_tools=(),
                changed_tools=(),
                quarantined_tools=(),
                proposed_prompt_version=None,
                invalidated_approvals=0,
            )

        removed: tuple[str, ...] = res["removed"]
        changed: tuple[str, ...] = res["changed"]
        linked_agent_id: str | None = res["linked_agent_id"]
        new_ver = int(res["new_version"])

        invalidated = 0
        affected_tools = set(removed) | set(changed)
        if linked_agent_id is not None and affected_tools:
            invalidated = await invalidate_stale_approvals_for_tools(
                self._automation_db,
                agent_id=linked_agent_id,
                new_manifest_version=new_ver,
                affected_tools=affected_tools,
            )

        return DriftReconcileResult(
            drifted=True,
            previous_version=int(res["previous_version"]),
            new_version=new_ver,
            added_tools=res["added"],
            removed_tools=removed,
            changed_tools=changed,
            quarantined_tools=res["quarantined"],
            proposed_prompt_version=res["proposed_prompt_version"],
            invalidated_approvals=invalidated,
            changed_details=res.get("changed_details", ()),
            added_details=res.get("added_details", ()),
        )
