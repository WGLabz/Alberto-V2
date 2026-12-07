"""End-to-End HITL Approval Engine with anti-TOCTOU tool_args_hash verification (P2-02)."""

from __future__ import annotations

import hmac
import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from alberto.core.config import Settings, get_settings
from alberto.core.db import open_sqlite
from alberto.core.ids import new_ulid
from alberto.models.domain.mcp import canonical_args_hash

WorkerResumeFn = Callable[[str, str, bool, str], Awaitable[dict[str, Any]]]


class ApprovalError(RuntimeError):
    """Raised when an approval is missing, expired, schema_changed, or already resolved."""


class ApprovalTamperError(PermissionError):
    """Raised when supplied tool_args_hash does not match stored SHA-256 (anti-TOCTOU)."""


def _iso_utc(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class ApprovalService:
    """Manages durable HITL approvals in automation.db and dispatches signed resumes."""

    def __init__(self, automation_db: Path) -> None:
        self._db = automation_db

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> ApprovalService:
        cfg = settings or get_settings()
        return cls(cfg.control_db_path("automation"))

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

        async with open_sqlite(self._db) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                await conn.execute(
                    """
                    INSERT INTO approvals(
                        id, request_id, agent_id, thread_id, a2a_task_id,
                        manifest_version, tool_name, tool_args_json, tool_args_hash,
                        reason, status, expires_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                    """,
                    (
                        approval_id,
                        request_id,
                        agent_id,
                        thread_id,
                        a2a_task_id,
                        manifest_version,
                        tool_name,
                        args_json,
                        args_hash,
                        reason,
                        exp_iso,
                    ),
                )
                await conn.execute("COMMIT;")
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise

        return {
            "id": approval_id,
            "agent_id": agent_id,
            "thread_id": thread_id,
            "tool_name": tool_name,
            "tool_args_hash": args_hash,
            "status": "pending",
            "expires_at": exp_iso,
        }

    async def list_approvals(self, *, status: str | None = "pending") -> list[dict[str, Any]]:
        async with open_sqlite(self._db) as conn:
            if status:
                async with conn.execute(
                    "SELECT * FROM approvals WHERE status = ? ORDER BY created_at DESC",
                    (status,),
                ) as cur:
                    return [dict(r) for r in await cur.fetchall()]
            async with conn.execute("SELECT * FROM approvals ORDER BY created_at DESC") as cur:
                return [dict(r) for r in await cur.fetchall()]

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
        async with open_sqlite(self._db) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                async with conn.execute(
                    "SELECT * FROM approvals WHERE id = ?", (approval_id,)
                ) as cur:
                    row = await cur.fetchone()
                if row is None:
                    await conn.execute("ROLLBACK;")
                    raise ApprovalError(f"Approval '{approval_id}' not found")

                current_status = str(row["status"])
                if current_status != "pending":
                    await conn.execute("ROLLBACK;")
                    raise ApprovalError(
                        f"Approval '{approval_id}' is not pending (status={current_status})"
                    )

                if str(row["expires_at"]) <= now_iso:
                    await conn.execute(
                        "UPDATE approvals SET status = 'expired', resolved_at = ? WHERE id = ?",
                        (now_iso, approval_id),
                    )
                    await conn.execute("COMMIT;")
                    raise ApprovalError(f"Approval '{approval_id}' has expired")

                stored_hash = str(row["tool_args_hash"])
                if not hmac.compare_digest(stored_hash, supplied_tool_args_hash):
                    await conn.execute("ROLLBACK;")
                    raise ApprovalTamperError(
                        "tool_args_hash mismatch — approval payload tampered (TOCTOU blocked)"
                    )

                await conn.execute(
                    """
                    UPDATE approvals
                    SET status = ?, decided_by = ?, resolved_at = ?
                    WHERE id = ?
                    """,
                    (decision, decided_by, now_iso, approval_id),
                )
                await conn.execute("COMMIT;")
                agent_id = str(row["agent_id"])
                thread_id = str(row["thread_id"])
            except (ApprovalError, ApprovalTamperError):
                raise
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise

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
