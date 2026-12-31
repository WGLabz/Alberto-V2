"""Typed repository helpers for uploaded_files, activity_log, and runtime_state.db."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from alberto.core.config import Settings, get_settings
from alberto.core.db import open_sqlite


async def record_uploaded_file(
    *,
    file_id: str,
    filename: str,
    mime_type: str,
    byte_size: int,
    sha256: str,
    storage_rel_path: str,
    purpose: str,
    owner_user_id: str | None = None,
    visibility: str = "shared",
    settings: Settings | None = None,
) -> None:
    """Persist uploaded_files metadata in automation.db."""
    cfg = settings or get_settings()
    async with open_sqlite(cfg.control_db_path("automation")) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT INTO uploaded_files(
                    id, filename, mime_type, byte_size, sha256, storage_rel_path, purpose,
                    owner_user_id, visibility
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    file_id,
                    filename,
                    mime_type,
                    byte_size,
                    sha256,
                    storage_rel_path,
                    purpose,
                    owner_user_id,
                    visibility,
                ),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def get_uploaded_file(
    file_id: str, settings: Settings | None = None
) -> dict[str, Any] | None:
    """Fetch uploaded_files row by id."""
    cfg = settings or get_settings()
    async with open_sqlite(cfg.control_db_path("automation")) as conn:
        async with conn.execute(
            """
            SELECT filename, mime_type, storage_rel_path, owner_user_id, visibility
            FROM uploaded_files WHERE id = ?
            """,
            (file_id,),
        ) as cur:
            row = await cur.fetchone()
    return dict(row) if row is not None else None


async def list_activity_delta(
    since_event_id: int = 0,
    *,
    limit: int = 100,
    settings: Settings | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Return (events newer than since_event_id, latest_event_id) from audit_logs.db."""
    cfg = settings or get_settings()
    async with open_sqlite(cfg.control_db_path("audit_logs")) as conn:
        async with conn.execute(
            "SELECT * FROM activity_log WHERE id > ? ORDER BY id ASC LIMIT ?",
            (since_event_id, limit),
        ) as cur:
            events = [dict(r) for r in await cur.fetchall()]
        async with conn.execute("SELECT COALESCE(MAX(id), 0) AS latest FROM activity_log") as c:
            row = await c.fetchone()
            latest = int(row["latest"]) if row is not None else 0
    return events, latest


async def get_telegram_post_counts(audit_db: Path) -> dict[str, int]:
    """Return cumulative Telegram Post Office inbound/outbound counts from audit_logs.db."""
    async with open_sqlite(audit_db) as conn:
        async with conn.execute(
            """
            SELECT
                SUM(CASE WHEN event_type = 'telegram.inbound' THEN 1 ELSE 0 END) AS inbound,
                SUM(CASE WHEN event_type = 'telegram.outbound' THEN 1 ELSE 0 END) AS outbound
            FROM activity_log
            """
        ) as cur:
            row = await cur.fetchone()
    if row is None:
        return {"inbound": 0, "outbound": 0}
    return {"inbound": int(row["inbound"] or 0), "outbound": int(row["outbound"] or 0)}


async def append_activity_log(
    audit_db: Path,
    *,
    request_id: str,
    from_agent_id: str,
    to_agent_id: str,
    event_type: str,
    summary: str,
    metadata: dict[str, Any] | None = None,
    duration_ms: int | None = None,
    source: str = "mesh_hub",
) -> None:
    async with open_sqlite(audit_db) as conn:
        await conn.execute(
            """
            INSERT INTO activity_log(
                request_id, source, from_agent_id, to_agent_id,
                event_type, summary, metadata_json, duration_ms
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                request_id,
                source,
                from_agent_id,
                to_agent_id,
                event_type,
                summary,
                json.dumps(metadata or {}),
                duration_ms,
            ),
        )


async def record_worker_heartbeat(rt_db: Path, agent_id: str) -> None:
    async with open_sqlite(rt_db) as conn:
        await conn.execute(
            """
            UPDATE worker_instances
            SET status = 'online',
                last_heartbeat_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
            WHERE agent_id = ?
            """,
            (agent_id,),
        )


async def mark_workers_offline(rt_db: Path, agent_ids: Sequence[str]) -> None:
    if not agent_ids:
        return
    async with open_sqlite(rt_db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            for agent_id in agent_ids:
                await conn.execute(
                    "UPDATE worker_instances SET status = 'offline' WHERE agent_id = ?",
                    (agent_id,),
                )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def upsert_worker_instance(
    rt_db: Path,
    *,
    agent_id: str,
    worker_instance_id: str,
    pid: int | None,
    port: int | None,
    loaded_runtime_version: int,
    loaded_prompt_version: int | None,
    loaded_manifest_version: int | None,
    status: str,
    restart_count: int,
    last_error: str | None,
) -> None:
    async with open_sqlite(rt_db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            if port is not None:
                await conn.execute(
                    "UPDATE worker_instances SET port = NULL WHERE port = ? AND agent_id != ?",
                    (port, agent_id),
                )
            await conn.execute(
                """
                INSERT INTO worker_instances(
                    agent_id, worker_instance_id, pid, port,
                    loaded_runtime_version, loaded_prompt_version,
                    loaded_manifest_version, status, restart_count,
                    last_heartbeat_at, last_error
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?, ?,
                    strftime('%Y-%m-%dT%H:%M:%fZ', 'now'), ?
                )
                ON CONFLICT(agent_id) DO UPDATE SET
                    worker_instance_id = excluded.worker_instance_id,
                    pid = excluded.pid,
                    port = excluded.port,
                    loaded_runtime_version = excluded.loaded_runtime_version,
                    loaded_prompt_version = excluded.loaded_prompt_version,
                    loaded_manifest_version = excluded.loaded_manifest_version,
                    status = excluded.status,
                    restart_count = excluded.restart_count,
                    last_heartbeat_at = excluded.last_heartbeat_at,
                    last_error = excluded.last_error
                """,
                (
                    agent_id,
                    worker_instance_id,
                    pid,
                    port,
                    loaded_runtime_version,
                    loaded_prompt_version,
                    loaded_manifest_version,
                    status,
                    restart_count,
                    last_error,
                ),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def record_event_dlq(
    rt_db: Path,
    *,
    dlq_id: str,
    event_id: str,
    topic: str,
    publisher_id: str,
    subscriber_id: str,
    correlation_id: str,
    causation_id: str,
    payload: dict[str, Any],
    attempts: int,
    error_type: str,
    error_message: str,
) -> None:
    """Persist a failed or backpressure-dropped AgentEventBus delivery to runtime_state.db."""
    async with open_sqlite(rt_db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT INTO event_bus_dlq(
                    id, event_id, topic, publisher_id, subscriber_id,
                    correlation_id, causation_id, payload_json,
                    attempts, error_type, error_message
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    dlq_id,
                    event_id,
                    topic,
                    publisher_id,
                    subscriber_id,
                    correlation_id,
                    causation_id,
                    json.dumps(payload),
                    attempts,
                    error_type,
                    error_message[:1000],
                ),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def list_event_dlq(
    rt_db: Path,
    *,
    include_replayed: bool = False,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """List dead-lettered event bus deliveries (newest first)."""
    sql = (
        "SELECT * FROM event_bus_dlq ORDER BY created_at DESC LIMIT ?"
        if include_replayed
        else (
            "SELECT * FROM event_bus_dlq WHERE replayed_at IS NULL "
            "ORDER BY created_at DESC LIMIT ?"
        )
    )
    async with open_sqlite(rt_db) as conn:
        async with conn.execute(sql, (max(1, min(limit, 200)),)) as cur:
            rows = [dict(r) for r in await cur.fetchall()]
    for r in rows:
        try:
            r["payload"] = json.loads(str(r.pop("payload_json", "{}")))
        except json.JSONDecodeError:
            r["payload"] = {}
    return rows


async def get_event_dlq(rt_db: Path, dlq_id: str) -> dict[str, Any] | None:
    """Fetch a single DLQ row by id."""
    async with open_sqlite(rt_db) as conn:
        async with conn.execute("SELECT * FROM event_bus_dlq WHERE id = ?", (dlq_id,)) as cur:
            row = await cur.fetchone()
    if row is None:
        return None
    item = dict(row)
    try:
        item["payload"] = json.loads(str(item.pop("payload_json", "{}")))
    except json.JSONDecodeError:
        item["payload"] = {}
    return item


async def mark_event_dlq_replayed(rt_db: Path, dlq_id: str) -> bool:
    """Mark a DLQ entry as replayed."""
    async with open_sqlite(rt_db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            cur = await conn.execute(
                """
                UPDATE event_bus_dlq
                SET replayed_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                WHERE id = ? AND replayed_at IS NULL
                """,
                (dlq_id,),
            )
            await conn.execute("COMMIT;")
            return cur.rowcount > 0
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
