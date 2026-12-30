"""10-Step Integration Schema Drift Pipeline (P2-01) + shared refresh & sweep runner."""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from alberto.core.config import Settings, get_settings
from alberto.core.fs import atomic_write_bytes
from alberto.core.ids import new_ulid
from alberto.models.domain.mcp import DiscoveredMCPTool, MCPServerConfig
from alberto.provisioning.catalog import resolve_secret_placeholders
from alberto.provisioning.prompts import (
    classify_tool_permission,
    compute_manifest_schema_hash,
)
from alberto.provisioning.service import ProvisioningService, deterministic_template_proposal
from alberto.stores.automation import (
    insert_attention_item,
    invalidate_stale_approvals_for_tools,
)
from alberto.stores.control import append_activity_log
from alberto.stores.provisioning import reconcile_manifest_drift_atomic
from alberto.stores.registry import list_integrations as repo_list_integrations

UNREACHABLE_ALERT_THRESHOLD = 3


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


def _format_drift_markdown(report: dict[str, Any]) -> tuple[str, str, str]:
    """Return (severity, summary, details_md) for a drifted integration report."""
    changed_details: list[dict[str, Any]] = list(report.get("changed_details") or [])
    added_details: list[dict[str, Any]] = list(report.get("added_details") or [])
    removed_tools: list[str] = list(report.get("removed_tools") or [])
    quarantined_tools: list[str] = list(report.get("quarantined_tools") or [])

    escalated = any(
        c.get("prev_class") == "read" and c.get("new_class") in ("write", "destructive")
        for c in changed_details
    )
    severity = "warning" if (quarantined_tools or removed_tools or escalated) else "info"
    summary = (
        f"Manifest v{report['previous_version']} → v{report['new_version']}: "
        f"{len(added_details)} added, {len(changed_details)} changed, "
        f"{len(removed_tools)} removed"
    )
    if quarantined_tools:
        summary += f", {len(quarantined_tools)} quarantined"

    lines = [
        f"**Integration:** `{report.get('display_label')}` (`{report.get('integration_id')}`)",
        f"**Manifest:** `v{report['previous_version']}` → `v{report['new_version']}` "
        f"({report.get('total_tools', 0)} tools)",
        f"**Worker restarted:** {'Yes' if report.get('restarted') else 'No'}",
    ]
    if report.get("invalidated_approvals"):
        lines.append(f"**Invalidated HITL approvals:** {report['invalidated_approvals']}")
    if report.get("proposed_prompt_version"):
        lines.append(f"**Proposed prompt draft:** `v{report['proposed_prompt_version']}`")

    if changed_details:
        lines.append("\n### Changed")
        for ch in changed_details:
            bits = [f"`{ch['tool_name']}` ({', '.join(ch.get('changes', []))})"]
            if ch.get("prev_class") != ch.get("new_class"):
                bits.append(f"`{ch.get('prev_class')}` → `{ch.get('new_class')}`")
            if (
                ch.get("prev_requires_approval") is not None
                and ch.get("prev_requires_approval") != ch.get("new_requires_approval")
            ):
                p = "on" if ch["prev_requires_approval"] else "off"
                n = "on" if ch["new_requires_approval"] else "off"
                bits.append(f"HITL: {p} → {n}")
            lines.append("- " + " · ".join(bits))

    if added_details:
        lines.append("\n### Added")
        for ad in added_details:
            tag = " · **quarantined**" if ad.get("quarantined") else ""
            lines.append(f"- `{ad['tool_name']}` (`{ad.get('permission_class')}`){tag}")

    if removed_tools:
        lines.append("\n### Removed")
        for rt in removed_tools:
            lines.append(f"- `{rt}`")

    return severity, summary, "\n".join(lines)


async def _emit_drift_audit(
    settings: Settings,
    *,
    event_type: str,
    summary: str,
    metadata: dict[str, Any],
    duration_ms: int | None = None,
    source: str = "maintenance",
    on_event: Any | None = None,
) -> None:
    try:
        await append_activity_log(
            settings.control_db_path("audit_logs"),
            request_id=new_ulid("req"),
            from_agent_id="admin-agent",
            to_agent_id="hub",
            event_type=event_type,
            summary=summary,
            metadata=metadata,
            duration_ms=duration_ms,
            source=source,
        )
    except Exception:
        pass
    if on_event is not None:
        try:
            on_event(event_type, {"summary": summary, **metadata})
        except Exception:
            pass


async def run_integration_refresh(
    integration_row: dict[str, Any],
    *,
    settings: Settings,
    vault: Any,
    provisioning: ProvisioningService,
    hub: Any | None = None,
    launcher: Any | None = None,
    source: str = "manual",
    on_event: Any | None = None,
) -> dict[str, Any]:
    """Discover live MCP tools for one integration, reconcile drift, restart awake worker, log."""
    integration_id = str(integration_row["id"])
    display_label = str(integration_row.get("display_label") or integration_id)
    raw_cfg = integration_row.get("endpoint_config_json")
    if not raw_cfg:
        raise ValueError("Integration has no MCP endpoint configuration to refresh")

    cfg_obj = json.loads(str(raw_cfg)) if isinstance(raw_cfg, str) else dict(raw_cfg)
    secret_map = await vault.get_owner_secrets("integration_instance", integration_id)
    server_cfg = resolve_secret_placeholders(MCPServerConfig(**cfg_obj), secret_map)

    t0 = time.monotonic()
    discovered = await provisioning.discover_mcp_tools(server_cfg)
    drift_svc = IntegrationDriftService.from_settings(settings)
    res = await drift_svc.reconcile_drift(
        integration_instance_id=integration_id,
        discovered_tools=discovered,
    )
    duration_ms = int((time.monotonic() - t0) * 1000)

    agent_id = integration_row.get("agent_id")
    restarted = False
    if (
        res.drifted
        and agent_id
        and hub is not None
        and launcher is not None
        and hub.get_registered(str(agent_id)) is not None
    ):
        hub.deregister_worker(str(agent_id))
        await launcher.stop_worker(str(agent_id))
        managed = await launcher.spawn_worker(str(agent_id))
        hub.register_worker(
            agent_id=str(agent_id),
            role="specialist",
            base_url=managed.base_url,
            worker_bearer_token=managed.bearer_token,
            hub_token=managed.hub_token,
        )
        restarted = True

    report: dict[str, Any] = {
        "integration_id": integration_id,
        "display_label": display_label,
        "agent_id": agent_id,
        "drifted": res.drifted,
        "previous_version": res.previous_version,
        "new_version": res.new_version,
        "total_tools": len(discovered),
        "added_tools": list(res.added_tools),
        "removed_tools": list(res.removed_tools),
        "changed_tools": list(res.changed_tools),
        "changed_details": list(res.changed_details),
        "added_details": list(res.added_details),
        "quarantined_tools": list(res.quarantined_tools),
        "proposed_prompt_version": res.proposed_prompt_version,
        "invalidated_approvals": res.invalidated_approvals,
        "restarted": restarted,
    }

    await _emit_drift_audit(
        settings,
        event_type="mcp.drift_detected" if res.drifted else "mcp.drift_check",
        summary=(
            f"MCP drift on {display_label}: v{res.previous_version}→v{res.new_version}"
            if res.drifted
            else f"MCP check clean on {display_label} ({len(discovered)} tools)"
        ),
        metadata={
            "integration_id": integration_id,
            "agent_id": agent_id,
            "drifted": res.drifted,
            "previous_version": res.previous_version,
            "new_version": res.new_version,
            "added": len(res.added_tools),
            "removed": len(res.removed_tools),
            "changed": len(res.changed_tools),
            "quarantined": len(res.quarantined_tools),
            "restarted": restarted,
        },
        duration_ms=duration_ms,
        source=source,
        on_event=on_event,
    )
    return report


async def _publish_admin_attention(
    settings: Settings,
    *,
    briefing_minion: Any | None,
    notification_engine: Any | None = None,
    title: str,
    summary: str,
    details_md: str,
    severity: str,
    metadata: dict[str, Any],
) -> None:
    """Publish via briefing-minion (HTML + Attention + WS) and notification_engine."""
    attention_id = ""
    published = False
    if briefing_minion is not None and hasattr(briefing_minion, "format_and_publish"):
        try:
            res = await briefing_minion.format_and_publish(
                source_type="agent",
                source_id="admin-agent",
                source_name="Admin Agent",
                title=title,
                summary=summary,
                details_md=details_md,
                severity=severity,
                metadata=metadata,
                caller_agent_id="admin-agent",
            )
            item = res.get("item") if isinstance(res, dict) else None
            if isinstance(item, dict) and item.get("id"):
                attention_id = str(item["id"])
            published = True
        except Exception:
            published = False
    if not published:
        item = await insert_attention_item(
            settings.control_db_path("automation"),
            item_id=new_ulid("att"),
            source_type="agent",
            source_id="admin-agent",
            source_name="Admin Agent",
            title=title,
            summary=summary,
            details_md=details_md,
            severity=severity,
            metadata_json=json.dumps(metadata),
        )
        if isinstance(item, dict) and item.get("id"):
            attention_id = str(item["id"])
    if notification_engine is not None and hasattr(notification_engine, "publish"):
        try:
            notification_engine.publish(
                kind="alert",
                severity=severity if severity in ("info", "warning", "urgent") else "info",
                title=title,
                body=summary or title,
                source_id="admin-agent",
                source_name="Admin Agent",
                action_route="/attention",
                attention_id=attention_id,
            )
        except Exception:
            pass


@dataclass
class MaintenanceTracker:
    """Snapshot of Hub maintenance & MCP drift sweep health (zero secrets, disk-persisted)."""

    last_run_at: str | None = None
    last_monotonic: float = 0.0
    last_duration_ms: int = 0
    last_checked: int = 0
    last_drifted: int = 0
    last_errors: list[dict[str, Any]] = field(default_factory=list)
    consecutive_failures: dict[str, int] = field(default_factory=dict)
    startup_delay_sec: float = 60.0
    boot_monotonic: float = field(default_factory=time.monotonic)
    state_path: Path | None = None

    @classmethod
    def load(
        cls, state_path: Path, *, startup_delay_sec: float = 60.0
    ) -> MaintenanceTracker:
        tracker = cls(startup_delay_sec=startup_delay_sec, state_path=state_path)
        if state_path.is_file():
            try:
                raw = json.loads(state_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    tracker.last_run_at = raw.get("last_run_at")
                    tracker.last_duration_ms = int(raw.get("last_duration_ms") or 0)
                    tracker.last_checked = int(raw.get("last_checked") or 0)
                    tracker.last_drifted = int(raw.get("last_drifted") or 0)
                    errs = raw.get("last_errors")
                    tracker.last_errors = list(errs) if isinstance(errs, list) else []
                    fails = raw.get("consecutive_failures")
                    if isinstance(fails, dict):
                        tracker.consecutive_failures = {
                            str(k): int(v) for k, v in fails.items()
                        }
            except Exception:
                pass
        return tracker

    def save(self) -> None:
        if self.state_path is None:
            return
        try:
            payload = {
                "last_run_at": self.last_run_at,
                "last_duration_ms": self.last_duration_ms,
                "last_checked": self.last_checked,
                "last_drifted": self.last_drifted,
                "last_errors": self.last_errors,
                "consecutive_failures": self.consecutive_failures,
            }
            encoded = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
            atomic_write_bytes(self.state_path, encoded, mode=0o600)
        except Exception:
            pass

    def should_run_drift_sweep(self, interval_sec: int, now_monotonic: float | None = None) -> bool:
        if interval_sec <= 0:
            return False
        now = time.monotonic() if now_monotonic is None else now_monotonic
        if self.startup_delay_sec > 0 and (now - self.boot_monotonic) < self.startup_delay_sec:
            return False
        if self.last_run_at is None:
            return True
        if self.last_monotonic == 0.0:
            # Loaded from disk after restart: compare ISO wall-clock timestamp
            try:
                last_dt = datetime.fromisoformat(self.last_run_at.replace("Z", "+00:00"))
                return (datetime.now(UTC) - last_dt).total_seconds() >= float(interval_sec)
            except Exception:
                return True
        return (now - self.last_monotonic) >= float(interval_sec)

    def snapshot(self, *, interval_sec: int) -> dict[str, Any]:
        return {
            "mcp_drift": {
                "interval_sec": int(interval_sec),
                "last_run_at": self.last_run_at,
                "last_duration_ms": self.last_duration_ms,
                "last_checked": self.last_checked,
                "last_drifted": self.last_drifted,
                "last_errors": list(self.last_errors),
            }
        }


async def run_all_integrations_drift_check(
    *,
    settings: Settings,
    vault: Any,
    provisioning: ProvisioningService,
    tracker: MaintenanceTracker,
    hub: Any | None = None,
    launcher: Any | None = None,
    briefing_minion: Any | None = None,
    notification_engine: Any | None = None,
    source: str = "maintenance",
    publish_attention: bool = True,
    failure_alert_threshold: int = UNREACHABLE_ALERT_THRESHOLD,
    on_event: Any | None = None,
) -> dict[str, Any]:
    """Sweep all active MCP integrations for drift, record telemetry, alert Attention Hub."""
    t0 = time.monotonic()
    rows = await repo_list_integrations(settings)
    targets = [r for r in rows if r.get("endpoint_config_json")]

    reports: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    drifted_count = 0

    for row in targets:
        int_id = str(row["id"])
        label = str(row.get("display_label") or int_id)
        try:
            rep = await run_integration_refresh(
                row,
                settings=settings,
                vault=vault,
                provisioning=provisioning,
                hub=hub,
                launcher=launcher,
                source=source,
                on_event=on_event,
            )
            tracker.consecutive_failures[int_id] = 0
            reports.append(rep)
            if rep["drifted"]:
                drifted_count += 1
                if publish_attention:
                    severity, summary, details_md = _format_drift_markdown(rep)
                    title = f"MCP drift: {label} (v{rep['previous_version']} → v{rep['new_version']})"
                    await _publish_admin_attention(
                        settings,
                        briefing_minion=briefing_minion,
                        notification_engine=notification_engine,
                        title=title,
                        summary=summary,
                        details_md=details_md,
                        severity=severity,
                        metadata={
                            "integration_id": int_id,
                            "previous_version": rep["previous_version"],
                            "new_version": rep["new_version"],
                            "drifted": True,
                        },
                    )
        except Exception as exc:  # noqa: BLE001
            fail_count = tracker.consecutive_failures.get(int_id, 0) + 1
            tracker.consecutive_failures[int_id] = fail_count
            err_msg = str(exc)
            errors.append(
                {
                    "integration_id": int_id,
                    "display_label": label,
                    "error": err_msg,
                    "consecutive_failures": fail_count,
                }
            )
            await _emit_drift_audit(
                settings,
                event_type="mcp.drift_unreachable",
                summary=f"MCP check failed for {label} ({fail_count}x): {err_msg[:120]}",
                metadata={
                    "integration_id": int_id,
                    "consecutive_failures": fail_count,
                    "error": err_msg[:300],
                },
                source=source,
                on_event=on_event,
            )
            if publish_attention and fail_count == failure_alert_threshold:
                await _publish_admin_attention(
                    settings,
                    briefing_minion=briefing_minion,
                    notification_engine=notification_engine,
                    title=f"MCP unreachable: {label}",
                    summary=f"Failed {fail_count} consecutive tool drift checks.",
                    details_md=(
                        f"**Integration:** `{label}` (`{int_id}`)\n"
                        f"**Consecutive failures:** {fail_count}\n"
                        f"**Last error:** `{err_msg}`"
                    ),
                    severity="warning",
                    metadata={"integration_id": int_id, "consecutive_failures": fail_count},
                )

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    tracker.last_run_at = datetime.now(UTC).isoformat()
    tracker.last_monotonic = time.monotonic()
    tracker.last_duration_ms = elapsed_ms
    tracker.last_checked = len(targets)
    tracker.last_drifted = drifted_count
    tracker.last_errors = errors
    tracker.save()

    return {
        "checked": len(targets),
        "drifted": drifted_count,
        "errors": errors,
        "duration_ms": elapsed_ms,
        "last_run_at": tracker.last_run_at,
        "reports": reports,
    }
