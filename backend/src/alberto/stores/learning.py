"""Typed SQLite store for the self-learning loop in data/control/automation.db."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from alberto.core.db import open_sqlite
from alberto.core.ids import new_ulid

_MAX_QUOTES = 8
_MAX_QUOTE_CHARS = 240
_WS_RE = re.compile(r"\s+")


def _now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def make_dedup_key(
    *,
    target_kind: str,
    target_id: str | None,
    title: str,
    summary: str = "",
) -> str:
    """Build a stable normalized deduplication key for merging recurring proposals."""
    norm_title = _WS_RE.sub(" ", (title or summary).strip().lower())
    norm_target = (target_id or "global").strip().lower()
    raw = f"{target_kind.strip().lower()}|{norm_target}|{norm_title}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _normalize_quote_list(raw: list[dict[str, Any]] | str | None) -> list[dict[str, Any]]:
    if not raw:
        return []
    items = json.loads(raw) if isinstance(raw, str) else list(raw)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        text = str(item.get("quote") or "").strip()[:_MAX_QUOTE_CHARS]
        if not text:
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        entry: dict[str, Any] = {"quote": text}
        if item.get("session_id"):
            entry["session_id"] = str(item["session_id"])[:80]
        if item.get("ts"):
            entry["ts"] = str(item["ts"])[:40]
        out.append(entry)
    return out[-_MAX_QUOTES:]


def _row_to_dict(row: Any) -> dict[str, Any]:
    quotes: list[dict[str, Any]] = []
    try:
        parsed = json.loads(str(row["evidence_quotes_json"] or "[]"))
        if isinstance(parsed, list):
            quotes = parsed
    except Exception:  # noqa: BLE001
        quotes = []
    return {
        "id": str(row["id"]),
        "dedup_key": str(row["dedup_key"]),
        "source": str(row["source"]),
        "target_kind": str(row["target_kind"]),
        "target_id": str(row["target_id"]) if row["target_id"] is not None else None,
        "title": str(row["title"]),
        "summary": str(row["summary"]),
        "evidence_count": int(row["evidence_count"]),
        "evidence_quotes": quotes,
        "proposed_diff": str(row["proposed_diff"]) if row["proposed_diff"] is not None else None,
        "status": str(row["status"]),
        "scope": str(row["scope"]),
        "owner_user_id": (
            str(row["owner_user_id"]) if row["owner_user_id"] is not None else None
        ),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
        "resolved_at": str(row["resolved_at"]) if row["resolved_at"] is not None else None,
    }


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------


async def get_learning_settings(db: Path) -> dict[str, str]:
    async with open_sqlite(db) as conn:
        async with conn.execute("SELECT key, value FROM learning_settings") as cur:
            return {str(r["key"]): str(r["value"]) for r in await cur.fetchall()}


async def set_learning_settings(db: Path, updates: dict[str, Any]) -> dict[str, str]:
    if not updates:
        return await get_learning_settings(db)
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            for k, v in updates.items():
                val = "true" if v is True else "false" if v is False else str(v)
                await conn.execute(
                    """
                    INSERT INTO learning_settings(key, value) VALUES (?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    """,
                    (str(k), val),
                )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
    return await get_learning_settings(db)


# ---------------------------------------------------------------------------
# Proposals
# ---------------------------------------------------------------------------


async def create_or_bump_proposal(
    db: Path,
    *,
    source: str,
    target_kind: str,
    target_id: str | None,
    title: str,
    summary: str,
    evidence_quotes: list[dict[str, Any]] | None = None,
    evidence_count_delta: int = 1,
    proposed_diff: str | None = None,
    scope: str = "household",
    owner_user_id: str | None = None,
    dedup_key: str | None = None,
) -> dict[str, Any]:
    """Insert a new pending proposal or bump evidence_count on an existing matching one."""
    dkey = dedup_key or make_dedup_key(
        target_kind=target_kind,
        target_id=target_id,
        title=title,
        summary=summary,
    )
    clean_title = title.strip()[:160]
    clean_summary = summary.strip()[:1200]
    new_quotes = _normalize_quote_list(evidence_quotes)
    now = _now_iso()
    delta = max(1, int(evidence_count_delta))

    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            async with conn.execute(
                """
                SELECT * FROM learning_proposals
                WHERE dedup_key = ? AND scope = ? AND status = 'pending'
                LIMIT 1
                """,
                (dkey, scope),
            ) as cur:
                existing = await cur.fetchone()

            if existing is not None:
                merged_quotes = _normalize_quote_list(
                    json.loads(str(existing["evidence_quotes_json"] or "[]")) + new_quotes
                )
                updated_diff = (
                    proposed_diff if proposed_diff is not None else existing["proposed_diff"]
                )
                updated_count = int(existing["evidence_count"]) + delta
                await conn.execute(
                    """
                    UPDATE learning_proposals
                    SET evidence_count = ?,
                        evidence_quotes_json = ?,
                        proposed_diff = ?,
                        summary = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        updated_count,
                        json.dumps(merged_quotes),
                        updated_diff,
                        clean_summary or str(existing["summary"]),
                        now,
                        str(existing["id"]),
                    ),
                )
                pid = str(existing["id"])
            else:
                pid = f"lrn_{new_ulid().lower()}"
                await conn.execute(
                    """
                    INSERT INTO learning_proposals(
                        id, dedup_key, source, target_kind, target_id,
                        title, summary, evidence_count, evidence_quotes_json,
                        proposed_diff, status, scope, owner_user_id,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?)
                    """,
                    (
                        pid,
                        dkey,
                        source,
                        target_kind,
                        target_id,
                        clean_title,
                        clean_summary,
                        delta,
                        json.dumps(new_quotes),
                        proposed_diff,
                        scope,
                        owner_user_id,
                        now,
                        now,
                    ),
                )

            async with conn.execute(
                "SELECT * FROM learning_proposals WHERE id = ?",
                (pid,),
            ) as cur:
                row = await cur.fetchone()
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise

    assert row is not None
    return _row_to_dict(row)


async def get_proposal(db: Path, proposal_id: str) -> dict[str, Any] | None:
    async with open_sqlite(db) as conn:
        async with conn.execute(
            "SELECT * FROM learning_proposals WHERE id = ?",
            (proposal_id,),
        ) as cur:
            row = await cur.fetchone()
    return _row_to_dict(row) if row is not None else None


async def list_proposals(
    db: Path,
    *,
    status: str | None = None,
    target_id: str | None = None,
    source: str | None = None,
    scope: str | None = None,
    scopes: list[str] | None = None,
    min_evidence: int = 1,
    limit: int = 100,
) -> list[dict[str, Any]]:
    clauses: list[str] = ["evidence_count >= ?"]
    params: list[Any] = [max(1, int(min_evidence))]
    if status:
        clauses.append("status = ?")
        params.append(status)
    if target_id:
        clauses.append("target_id = ?")
        params.append(target_id)
    if source:
        clauses.append("source = ?")
        params.append(source)
    if scope:
        clauses.append("scope = ?")
        params.append(scope)
    elif scopes is not None:
        if not scopes:
            return []
        placeholders = ",".join("?" for _ in scopes)
        clauses.append(f"scope IN ({placeholders})")
        params.extend(scopes)

    where_sql = f"WHERE {' AND '.join(clauses)}"
    params.append(max(1, min(int(limit), 500)))
    async with open_sqlite(db) as conn:
        async with conn.execute(
            f"""
            SELECT * FROM learning_proposals
            {where_sql}
            ORDER BY
                CASE status WHEN 'pending' THEN 0 ELSE 1 END,
                evidence_count DESC,
                updated_at DESC
            LIMIT ?
            """,
            tuple(params),
        ) as cur:
            rows = await cur.fetchall()
    return [_row_to_dict(r) for r in rows]


async def resolve_proposal(
    db: Path,
    proposal_id: str,
    *,
    status: str,
    proposed_diff: str | None = None,
) -> dict[str, Any] | None:
    if status not in ("pending", "approved", "dismissed", "applied"):
        raise ValueError(f"Invalid learning proposal status: {status!r}")
    now = _now_iso()
    resolved_at = None if status == "pending" else now
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            if proposed_diff is not None:
                await conn.execute(
                    """
                    UPDATE learning_proposals
                    SET status = ?, proposed_diff = ?, updated_at = ?, resolved_at = ?
                    WHERE id = ?
                    """,
                    (status, proposed_diff, now, resolved_at, proposal_id),
                )
            else:
                await conn.execute(
                    """
                    UPDATE learning_proposals
                    SET status = ?, updated_at = ?, resolved_at = ?
                    WHERE id = ?
                    """,
                    (status, now, resolved_at, proposal_id),
                )
            async with conn.execute(
                "SELECT * FROM learning_proposals WHERE id = ?",
                (proposal_id,),
            ) as cur:
                row = await cur.fetchone()
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
    return _row_to_dict(row) if row is not None else None


async def summarize_proposals(db: Path) -> dict[str, Any]:
    """Return compact counts and top pending proposals for admin-agent inventory."""
    async with open_sqlite(db) as conn:
        async with conn.execute(
            "SELECT status, COUNT(*) AS cnt FROM learning_proposals GROUP BY status"
        ) as cur:
            by_status = {str(r["status"]): int(r["cnt"]) for r in await cur.fetchall()}
        async with conn.execute(
            """
            SELECT source, COUNT(*) AS cnt
            FROM learning_proposals
            WHERE status = 'pending'
            GROUP BY source
            """
        ) as cur:
            pending_by_source = {str(r["source"]): int(r["cnt"]) for r in await cur.fetchall()}
        async with conn.execute(
            """
            SELECT id, title, source, target_kind, target_id, evidence_count, scope
            FROM learning_proposals
            WHERE status = 'pending'
            ORDER BY evidence_count DESC, updated_at DESC
            LIMIT 5
            """
        ) as cur:
            top_pending = [
                {
                    "id": str(r["id"]),
                    "title": str(r["title"]),
                    "source": str(r["source"]),
                    "target_kind": str(r["target_kind"]),
                    "target_id": str(r["target_id"]) if r["target_id"] is not None else None,
                    "evidence_count": int(r["evidence_count"]),
                    "scope": str(r["scope"]),
                }
                for r in await cur.fetchall()
            ]
    return {
        "counts": {
            "pending": by_status.get("pending", 0),
            "approved": by_status.get("approved", 0),
            "applied": by_status.get("applied", 0),
            "dismissed": by_status.get("dismissed", 0),
        },
        "pending_by_source": pending_by_source,
        "top_pending": top_pending,
    }


async def read_recent_session_turns(
    sessions_db: Path,
    *,
    since_iso: str,
    max_turns: int = 120,
) -> list[dict[str, Any]]:
    """Read bounded recent user/assistant turns from a bot's sessions.db (read-only query)."""
    if not sessions_db.is_file():
        return []
    async with open_sqlite(sessions_db) as conn:
        try:
            async with conn.execute(
                """
                SELECT m.session_id, m.role, m.content, m.created_at, s.user_id
                FROM messages m
                LEFT JOIN sessions s ON s.id = m.session_id
                WHERE m.created_at >= ?
                  AND m.role IN ('user', 'assistant')
                  AND LENGTH(TRIM(COALESCE(m.content, ''))) > 0
                ORDER BY m.created_at DESC
                LIMIT ?
                """,
                (since_iso, max(1, min(int(max_turns), 500))),
            ) as cur:
                rows = await cur.fetchall()
        except Exception:  # noqa: BLE001
            return []
    out = [
        {
            "session_id": str(r["session_id"]),
            "role": str(r["role"]),
            "content": str(r["content"])[:800],
            "created_at": str(r["created_at"]),
            "user_id": str(r["user_id"]) if r["user_id"] is not None else None,
        }
        for r in reversed(rows)
    ]
    return out
