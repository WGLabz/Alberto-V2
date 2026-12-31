"""Typed SQLite store for Memory Harvest tables in data/control/automation.db & registry.db."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from alberto.core.db import open_sqlite


def _now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------


async def get_harvest_settings(db: Path) -> dict[str, str]:
    async with open_sqlite(db) as conn:
        async with conn.execute("SELECT key, value FROM harvest_settings") as cur:
            return {str(r["key"]): str(r["value"]) for r in await cur.fetchall()}


async def set_harvest_settings(db: Path, updates: dict[str, Any]) -> dict[str, str]:
    if not updates:
        return await get_harvest_settings(db)
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            for k, v in updates.items():
                val = "true" if v is True else "false" if v is False else str(v)
                await conn.execute(
                    """
                    INSERT INTO harvest_settings(key, value) VALUES (?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    """,
                    (str(k), val),
                )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
    return await get_harvest_settings(db)


# ---------------------------------------------------------------------------
# Recipes
# ---------------------------------------------------------------------------


async def upsert_recipe(
    db: Path,
    *,
    recipe_id: str,
    agent_id: str,
    tool_name: str,
    source: str,
    spec_json: str,
    interval_sec: int = 1800,
    volatility: str = "slow",
    wake_policy: str = "wake",
    scope: str = "user",
    owner_id: str | None = None,
    enabled: bool = True,
    status: str = "active",
    schema_hash: str = "",
    next_run_at: str | None = None,
) -> dict[str, Any]:
    now = _now_iso()
    next_at = next_run_at or now
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT INTO harvest_recipes(
                    recipe_id, agent_id, tool_name, source, spec_json,
                    interval_sec, volatility, wake_policy, scope, owner_id,
                    enabled, status, schema_hash, next_run_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(agent_id, tool_name) DO UPDATE SET
                    source = excluded.source,
                    spec_json = excluded.spec_json,
                    interval_sec = excluded.interval_sec,
                    volatility = excluded.volatility,
                    wake_policy = excluded.wake_policy,
                    scope = excluded.scope,
                    owner_id = excluded.owner_id,
                    status = excluded.status,
                    schema_hash = excluded.schema_hash,
                    updated_at = excluded.updated_at
                """,
                (
                    recipe_id,
                    agent_id,
                    tool_name,
                    source,
                    spec_json,
                    int(interval_sec),
                    volatility,
                    wake_policy,
                    scope,
                    owner_id,
                    1 if enabled else 0,
                    status,
                    schema_hash,
                    next_at,
                    now,
                    now,
                ),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
    row = await get_recipe_by_agent_tool(db, agent_id=agent_id, tool_name=tool_name)
    if row is None:
        raise RuntimeError(f"Failed to reload upserted recipe {agent_id}:{tool_name}")
    return row


async def get_recipe(db: Path, recipe_id: str) -> dict[str, Any] | None:
    async with open_sqlite(db) as conn:
        async with conn.execute(
            "SELECT * FROM harvest_recipes WHERE recipe_id = ?",
            (recipe_id,),
        ) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def get_recipe_by_agent_tool(
    db: Path, *, agent_id: str, tool_name: str
) -> dict[str, Any] | None:
    async with open_sqlite(db) as conn:
        async with conn.execute(
            "SELECT * FROM harvest_recipes WHERE agent_id = ? AND tool_name = ?",
            (agent_id, tool_name),
        ) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def list_recipes(
    db: Path,
    *,
    agent_id: str | None = None,
    enabled_only: bool = False,
    status: str | None = None,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if agent_id is not None:
        clauses.append("agent_id = ?")
        params.append(agent_id)
    if enabled_only:
        clauses.append("enabled = 1")
    if status is not None:
        clauses.append("status = ?")
        params.append(status)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    async with open_sqlite(db) as conn:
        async with conn.execute(
            f"SELECT * FROM harvest_recipes {where} ORDER BY COALESCE(next_run_at, ''), recipe_id",  # noqa: S608
            params,
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def list_due_recipes(db: Path, *, now_iso: str) -> list[dict[str, Any]]:
    async with open_sqlite(db) as conn:
        async with conn.execute(
            """
            SELECT * FROM harvest_recipes
            WHERE enabled = 1 AND status = 'active'
              AND (next_run_at IS NULL OR next_run_at <= ?)
            ORDER BY COALESCE(next_run_at, ''), recipe_id
            """,
            (now_iso,),
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def patch_recipe(
    db: Path,
    recipe_id: str,
    *,
    enabled: bool | None = None,
    interval_sec: int | None = None,
    volatility: str | None = None,
    wake_policy: str | None = None,
    status: str | None = None,
    fail_count: int | None = None,
    last_error: str | None = None,
    clear_error: bool = False,
) -> dict[str, Any] | None:
    sets: list[str] = ["updated_at = ?"]
    params: list[Any] = [_now_iso()]
    if enabled is not None:
        sets.append("enabled = ?")
        params.append(1 if enabled else 0)
    if interval_sec is not None:
        sets.append("interval_sec = ?")
        params.append(int(interval_sec))
    if volatility is not None:
        sets.append("volatility = ?")
        params.append(volatility)
    if wake_policy is not None:
        sets.append("wake_policy = ?")
        params.append(wake_policy)
    if status is not None:
        sets.append("status = ?")
        params.append(status)
    if fail_count is not None:
        sets.append("fail_count = ?")
        params.append(int(fail_count))
    if clear_error:
        sets.append("last_error = NULL")
    elif last_error is not None:
        sets.append("last_error = ?")
        params.append(last_error)
    params.append(recipe_id)
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                f"UPDATE harvest_recipes SET {', '.join(sets)} WHERE recipe_id = ?",  # noqa: S608
                params,
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
    return await get_recipe(db, recipe_id)


async def bulk_set_recipes_enabled(
    db: Path,
    *,
    enabled: bool,
    include_fast: bool = False,
) -> int:
    """Bulk enable/disable harvest recipes in one transaction (skips fast on enable)."""
    now = _now_iso()
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            if enabled:
                if include_fast:
                    cur = await conn.execute(
                        """
                        UPDATE harvest_recipes
                        SET enabled = 1, status = 'active', fail_count = 0,
                            last_error = NULL, updated_at = ?
                        """,
                        (now,),
                    )
                else:
                    cur = await conn.execute(
                        """
                        UPDATE harvest_recipes
                        SET enabled = 1, status = 'active', fail_count = 0,
                            last_error = NULL, updated_at = ?
                        WHERE volatility != 'fast'
                        """,
                        (now,),
                    )
            else:
                cur = await conn.execute(
                    """
                    UPDATE harvest_recipes
                    SET enabled = 0, status = 'disabled', updated_at = ?
                    """,
                    (now,),
                )
            count = int(cur.rowcount or 0)
            await conn.execute("COMMIT;")
            return count
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def reset_auth_required_recipes(
    automation_db: Path,
    registry_db: Path,
    *,
    integration_instance_id: str,
) -> int:
    """Re-activate auth_required harvest recipes for an integration after OAuth reconnect."""
    if not integration_instance_id:
        return 0
    async with open_sqlite(registry_db, read_only=True) as rconn:
        async with rconn.execute(
            "SELECT id FROM agents WHERE integration_instance_id = ?",
            (integration_instance_id,),
        ) as cur:
            agent_ids = [str(r["id"]) for r in await cur.fetchall()]
    if not agent_ids:
        return 0
    now = _now_iso()
    ph = ",".join("?" for _ in agent_ids)
    async with open_sqlite(automation_db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            cur = await conn.execute(
                f"""
                UPDATE harvest_recipes
                SET enabled = 1, status = 'active', fail_count = 0,
                    last_error = NULL, updated_at = ?
                WHERE agent_id IN ({ph}) AND status = 'auth_required'
                """,  # noqa: S608
                [now, *agent_ids],
            )
            count = int(cur.rowcount or 0)
            await conn.execute("COMMIT;")
            return count
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def record_recipe_success(
    db: Path, *, recipe_id: str, now_iso: str, interval_sec: int
) -> None:
    next_dt = datetime.fromisoformat(now_iso.replace("Z", "+00:00")) + timedelta(
        seconds=int(interval_sec)
    )
    next_iso = next_dt.astimezone(UTC).isoformat().replace("+00:00", "Z")
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                UPDATE harvest_recipes
                SET fail_count = 0, last_error = NULL, last_run_at = ?,
                    next_run_at = ?, updated_at = ?
                WHERE recipe_id = ?
                """,
                (now_iso, next_iso, now_iso, recipe_id),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def record_recipe_failure(
    db: Path,
    *,
    recipe_id: str,
    error: str,
    now_iso: str,
    fail_disable_after: int = 3,
    auth_error: bool = False,
) -> tuple[int, str]:
    """Increment fail_count (or pause immediately on auth error). Returns (fail_count, status)."""
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            async with conn.execute(
                "SELECT fail_count, status, interval_sec FROM harvest_recipes WHERE recipe_id = ?",
                (recipe_id,),
            ) as cur:
                row = await cur.fetchone()
            if row is None:
                await conn.execute("COMMIT;")
                return 0, "disabled"
            new_fails = int(row["fail_count"]) + 1
            if auth_error:
                new_status = "auth_required"
            elif new_fails >= max(1, int(fail_disable_after)):
                new_status = "disabled"
            else:
                new_status = str(row["status"])
            next_dt = datetime.fromisoformat(now_iso.replace("Z", "+00:00")) + timedelta(
                seconds=int(row["interval_sec"])
            )
            next_iso = next_dt.astimezone(UTC).isoformat().replace("+00:00", "Z")
            await conn.execute(
                """
                UPDATE harvest_recipes
                SET fail_count = ?, status = ?, last_error = ?,
                    next_run_at = ?, updated_at = ?
                WHERE recipe_id = ?
                """,
                (new_fails, new_status, error[:500], next_iso, now_iso, recipe_id),
            )
            await conn.execute("COMMIT;")
            return new_fails, new_status
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def delete_recipe(db: Path, recipe_id: str) -> int:
    """Delete a single harvest recipe (and cascading harvest_items)."""
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            cur = await conn.execute(
                "DELETE FROM harvest_recipes WHERE recipe_id = ?",
                (recipe_id,),
            )
            await conn.execute("COMMIT;")
            return cur.rowcount
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def delete_recipes_for_agent(db: Path, agent_id: str) -> int:
    """Purge recipes (and cascading harvest_items) for a removed integration."""
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            cur = await conn.execute(
                "DELETE FROM harvest_recipes WHERE agent_id = ?",
                (agent_id,),
            )
            await conn.execute("COMMIT;")
            return cur.rowcount
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


# ---------------------------------------------------------------------------
# Items (per-recipe delta state)
# ---------------------------------------------------------------------------


async def clear_harvest_items(db: Path, *, agent_id: str | None = None) -> int:
    """Clear cached delta snapshots in harvest_items (all or for one agent_id)."""
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            if agent_id:
                cur = await conn.execute(
                    """
                    DELETE FROM harvest_items
                    WHERE recipe_id IN (
                        SELECT recipe_id FROM harvest_recipes WHERE agent_id = ?
                    )
                    """,
                    (agent_id,),
                )
            else:
                cur = await conn.execute("DELETE FROM harvest_items")
            count = int(cur.rowcount or 0)
            await conn.execute("COMMIT;")
            return count
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def get_recipe_items(db: Path, recipe_id: str) -> dict[str, dict[str, Any]]:
    async with open_sqlite(db) as conn:
        async with conn.execute(
            "SELECT * FROM harvest_items WHERE recipe_id = ?",
            (recipe_id,),
        ) as cur:
            return {str(r["item_key"]): dict(r) for r in await cur.fetchall()}


async def apply_item_deltas(
    db: Path,
    *,
    recipe_id: str,
    upserts: list[tuple[str, str, str]],  # (item_key, content_sha, payload_json)
    deletes: list[str],
    now_iso: str,
) -> None:
    """Atomically commit item state changes after downstream publish succeeds."""
    if not upserts and not deletes:
        return
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            for item_key, content_sha, payload_json in upserts:
                await conn.execute(
                    """
                    INSERT INTO harvest_items(
                        recipe_id, item_key, content_sha, payload_json, first_seen, last_seen
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(recipe_id, item_key) DO UPDATE SET
                        content_sha = excluded.content_sha,
                        payload_json = excluded.payload_json,
                        last_seen = excluded.last_seen
                    """,
                    (recipe_id, item_key, content_sha, payload_json, now_iso, now_iso),
                )
            for item_key in deletes:
                await conn.execute(
                    "DELETE FROM harvest_items WHERE recipe_id = ? AND item_key = ?",
                    (recipe_id, item_key),
                )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


# ---------------------------------------------------------------------------
# Runs & Steps (Telemetry)
# ---------------------------------------------------------------------------


async def create_run(
    db: Path,
    *,
    run_id: str,
    trigger: str,
    started_at: str | None = None,
) -> dict[str, Any]:
    ts = started_at or _now_iso()
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT INTO harvest_runs(run_id, trigger, started_at, status)
                VALUES (?, ?, ?, 'running')
                """,
                (run_id, trigger, ts),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
    row = await get_run(db, run_id)
    if row is None:
        raise RuntimeError(f"Failed to reload created run {run_id}")
    return row


async def finish_run(
    db: Path,
    *,
    run_id: str,
    status: str,
    finished_at: str | None = None,
    duration_ms: int | None = None,
    counts: dict[str, int] | None = None,
    memory_decision: str | None = None,
    error: str | None = None,
) -> dict[str, Any] | None:
    ts = finished_at or _now_iso()
    sets = ["status = ?", "finished_at = ?"]
    params: list[Any] = [status, ts]
    if duration_ms is not None:
        sets.append("duration_ms = ?")
        params.append(int(duration_ms))
    allowed_count_cols = {
        "recipes",
        "calls",
        "workers_woken",
        "items_seen",
        "added",
        "changed",
        "removed",
        "skipped_fast",
        "clusters",
        "minion_calls",
        "entities_saved",
        "facts_saved",
        "conflicts",
        "backlog_clusters",
    }
    for col, val in (counts or {}).items():
        if col in allowed_count_cols:
            sets.append(f"{col} = ?")
            params.append(int(val))
    if memory_decision is not None:
        sets.append("memory_decision = ?")
        params.append(memory_decision[:500])
    if error is not None:
        sets.append("error = ?")
        params.append(error[:1000])
    params.append(run_id)
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                f"UPDATE harvest_runs SET {', '.join(sets)} WHERE run_id = ?",  # noqa: S608
                params,
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise
    return await get_run(db, run_id)


async def recover_interrupted_runs(db: Path) -> int:
    """Mark any orphaned 'running' runs from a prior crash/restart as 'interrupted'."""
    now = _now_iso()
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            cur = await conn.execute(
                """
                UPDATE harvest_runs
                SET status = 'interrupted',
                    finished_at = ?,
                    error = COALESCE(error, 'Hub restarted during run')
                WHERE status = 'running'
                """,
                (now,),
            )
            await conn.execute("COMMIT;")
            return cur.rowcount
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def get_run(db: Path, run_id: str) -> dict[str, Any] | None:
    async with open_sqlite(db) as conn:
        async with conn.execute(
            "SELECT * FROM harvest_runs WHERE run_id = ?",
            (run_id,),
        ) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def list_runs(
    db: Path,
    *,
    limit: int = 25,
    status: str | None = None,
    before: str | None = None,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if before:
        clauses.append("started_at < ?")
        params.append(before)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(max(1, min(int(limit), 200)))
    async with open_sqlite(db) as conn:
        async with conn.execute(
            f"SELECT * FROM harvest_runs {where} ORDER BY started_at DESC LIMIT ?",  # noqa: S608
            params,
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def insert_run_step(
    db: Path,
    *,
    run_id: str,
    seq: int,
    stage: str,
    status: str,
    started_at: str,
    parent_seq: int | None = None,
    recipe_id: str | None = None,
    agent_id: str | None = None,
    tool_name: str | None = None,
    args_json: str | None = None,
    duration_ms: int | None = None,
    counts_json: str | None = None,
    sample_json: str | None = None,
    error: str | None = None,
) -> None:
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            await conn.execute(
                """
                INSERT INTO harvest_run_steps(
                    run_id, seq, parent_seq, stage, recipe_id, agent_id, tool_name,
                    args_json, status, started_at, duration_ms, counts_json, sample_json, error
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    int(seq),
                    parent_seq,
                    stage,
                    recipe_id,
                    agent_id,
                    tool_name,
                    args_json,
                    status,
                    started_at,
                    duration_ms,
                    counts_json,
                    sample_json,
                    error[:1000] if error else None,
                ),
            )
            await conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


async def list_run_steps(db: Path, run_id: str) -> list[dict[str, Any]]:
    async with open_sqlite(db) as conn:
        async with conn.execute(
            "SELECT * FROM harvest_run_steps WHERE run_id = ? ORDER BY seq ASC",
            (run_id,),
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def prune_old_runs(db: Path, *, retention_days: int = 14, max_runs: int = 500) -> int:
    cutoff = (
        (datetime.now(UTC) - timedelta(days=max(1, int(retention_days))))
        .isoformat()
        .replace("+00:00", "Z")
    )
    async with open_sqlite(db) as conn:
        await conn.execute("BEGIN IMMEDIATE;")
        try:
            cur1 = await conn.execute(
                "DELETE FROM harvest_runs WHERE status != 'running' AND started_at < ?",
                (cutoff,),
            )
            cur2 = await conn.execute(
                """
                DELETE FROM harvest_runs
                WHERE status != 'running' AND run_id NOT IN (
                    SELECT run_id FROM harvest_runs ORDER BY started_at DESC LIMIT ?
                )
                """,
                (max(1, int(max_runs)),),
            )
            await conn.execute("COMMIT;")
            return cur1.rowcount + cur2.rowcount
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK;")
            raise


# ---------------------------------------------------------------------------
# Vetting helper
# ---------------------------------------------------------------------------


async def list_stale_agent_ids(db: Path) -> set[str]:
    """Return agent_ids whose harvest recipes are auth_required or auto-disabled after failures."""
    try:
        async with open_sqlite(db, read_only=True) as conn:
            async with conn.execute(
                """
                SELECT DISTINCT agent_id FROM harvest_recipes
                WHERE status = 'auth_required' OR (status = 'disabled' AND fail_count > 0)
                """
            ) as cur:
                return {str(r["agent_id"]) for r in await cur.fetchall()}
    except Exception:  # noqa: BLE001
        return set()


async def list_active_item_keys_by_agent(db: Path) -> dict[str, set[str]]:
    """Return {agent_id: {item_key, ...}} for all currently active harvested items."""
    out: dict[str, set[str]] = {}
    async with open_sqlite(db) as conn:
        async with conn.execute(
            """
            SELECT r.agent_id, i.item_key
            FROM harvest_items i
            JOIN harvest_recipes r ON r.recipe_id = i.recipe_id
            WHERE r.enabled = 1 AND r.status = 'active'
            """
        ) as cur:
            for row in await cur.fetchall():
                out.setdefault(str(row["agent_id"]), set()).add(str(row["item_key"]))
    return out


# ---------------------------------------------------------------------------
# Registry helper
# ---------------------------------------------------------------------------


async def list_integration_agents_with_tools(registry_db: Path) -> list[dict[str, Any]]:
    """Return active integration bots with their provider_id, ownership, and harvestable tools."""
    async with open_sqlite(registry_db) as conn:
        async with conn.execute(
            """
            SELECT a.id AS agent_id, a.name AS agent_name, a.owner_user_id, a.visibility,
                   i.id AS integration_id, i.provider_id, i.active_manifest_version
            FROM agents a
            JOIN integration_instances i ON i.id = a.integration_instance_id
            WHERE a.role = 'specialist'
              AND COALESCE(a.category, 'bot') NOT IN ('minion', 'scout')
              AND a.lifecycle_status NOT IN ('disabled', 'detached', 'archived')
            ORDER BY a.id ASC
            """
        ) as cur:
            agents = [dict(r) for r in await cur.fetchall()]

        results: list[dict[str, Any]] = []
        for agt in agents:
            async with conn.execute(
                """
                SELECT t.tool_name, t.description, t.input_schema_json,
                       t.mcp_annotations_json, t.permission_class
                FROM integration_tools t
                JOIN integration_manifests m ON m.id = t.manifest_id
                LEFT JOIN agent_tool_permissions p
                    ON p.agent_id = ? AND p.tool_id = t.id
                WHERE m.integration_instance_id = ?
                  AND m.manifest_version = ?
                  AND COALESCE(p.enabled, 1) = 1
                  AND COALESCE(p.quarantined, 0) = 0
                  AND COALESCE(p.harvest_enabled, 1) = 1
                ORDER BY t.tool_name ASC
                """,
                (agt["agent_id"], agt["integration_id"], agt["active_manifest_version"]),
            ) as tcur:
                tools = [dict(r) for r in await tcur.fetchall()]
            agt["tools"] = tools
            results.append(agt)
        return results
