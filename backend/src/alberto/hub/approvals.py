"""End-to-End HITL Approval Engine with anti-TOCTOU tool_args_hash verification (P2-02)."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from alberto.core.config import Settings, get_settings
from alberto.core.ids import new_ulid
from alberto.models.domain.mcp import canonical_args_hash
from alberto.stores.automation import (
    expire_overdue_approvals,
    insert_approval,
    resolve_approval_atomic,
)
from alberto.stores.automation import (
    list_approvals as store_list_approvals,
)

WorkerResumeFn = Callable[[str, str, bool, str], Awaitable[dict[str, Any]]]


class ApprovalError(RuntimeError):
    """Raised when an approval is missing, expired, schema_changed, or already resolved."""


class ApprovalTamperError(PermissionError):
    """Raised when supplied tool_args_hash does not match stored SHA-256 (anti-TOCTOU)."""


def _iso_utc(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class ApprovalService:
    """Manages durable HITL approvals in automation.db and dispatches signed resumes."""

    def __init__(
        self,
        automation_db: Path,
        *,
        on_event: Callable[[str, dict[str, Any]], Any] | None = None,
    ) -> None:
        self._db = automation_db
        self._on_event = on_event

    @classmethod
    def from_settings(
        cls,
        settings: Settings | None = None,
        *,
        on_event: Callable[[str, dict[str, Any]], Any] | None = None,
    ) -> ApprovalService:
        cfg = settings or get_settings()
        return cls(cfg.control_db_path("automation"), on_event=on_event)

    async def create_approval(
        self,
        *,
        request_id: str,
        agent_id: str,
        thread_id: str,
        a2a_task_id: str,
        tool_name: str,
        tool_args: dict[str, Any],
        manifest_version: int | None = None,
        reason: str = "",
        ttl_sec: int = 900,
    ) -> dict[str, Any]:
        approval_id = new_ulid("apr")
        args_hash = canonical_args_hash(tool_name, tool_args)
        now = datetime.now(UTC)
        exp_iso = _iso_utc(now + timedelta(seconds=ttl_sec))
        args_json = json.dumps(tool_args, sort_keys=True)

        await insert_approval(
            self._db,
            approval_id=approval_id,
            request_id=request_id,
            agent_id=agent_id,
            thread_id=thread_id,
            a2a_task_id=a2a_task_id,
            manifest_version=manifest_version,
            tool_name=tool_name,
            tool_args_json=args_json,
            tool_args_hash=args_hash,
            reason=reason,
            expires_at_iso=exp_iso,
        )

        record = {
            "id": approval_id,
            "agent_id": agent_id,
            "thread_id": thread_id,
            "tool_name": tool_name,
            "tool_args": tool_args,
            "tool_args_hash": args_hash,
            "reason": reason,
            "status": "pending",
            "expires_at": exp_iso,
        }
        if self._on_event is not None:
            self._on_event("approval.created", record)
            self._on_event(
                "bot.status_changed",
                {"agent_id": agent_id, "status": "input_required"},
            )
        return record

    async def list_approvals(self, *, status: str | None = "pending") -> list[dict[str, Any]]:
        now_iso = _iso_utc(datetime.now(UTC))
        await expire_overdue_approvals(self._db, now_iso=now_iso)
        return await store_list_approvals(self._db, status=status)

    async def decide_approval(
        self,
        *,
        approval_id: str,
        decision: Literal["approved", "denied"],
        supplied_tool_args_hash: str,
        decided_by: str = "owner",
        worker_resume_fn: WorkerResumeFn | None = None,
    ) -> dict[str, Any]:
        """Verify expiry + anti-TOCTOU SHA-256 hash, resolve row, and resume worker checkpoint."""
        now_iso = _iso_utc(datetime.now(UTC))
        outcome, row = await resolve_approval_atomic(
            self._db,
            approval_id=approval_id,
            decision=decision,
            supplied_tool_args_hash=supplied_tool_args_hash,
            decided_by=decided_by,
            now_iso=now_iso,
        )
        if outcome == "not_found" or row is None:
            raise ApprovalError(f"Approval '{approval_id}' not found")
        if outcome == "not_pending":
            raise ApprovalError(
                f"Approval '{approval_id}' is not pending (status={row['status']})"
            )
        if outcome == "expired":
            raise ApprovalError(f"Approval '{approval_id}' has expired")
        if outcome == "hash_mismatch":
            raise ApprovalTamperError(
                "tool_args_hash mismatch — approval payload tampered (TOCTOU blocked)"
            )

        agent_id = str(row["agent_id"])
        thread_id = str(row["thread_id"])
        stored_hash = str(row["tool_args_hash"])

        resume_result: dict[str, Any] | None = None
        if worker_resume_fn is not None:
            resume_result = await worker_resume_fn(
                agent_id,
                thread_id,
                decision == "approved",
                stored_hash,
            )

        return {
            "id": approval_id,
            "status": decision,
            "agent_id": agent_id,
            "thread_id": thread_id,
            "resume_result": resume_result,
        }
