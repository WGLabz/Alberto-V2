"""Scope-aware RetentionManager sweeps (never prunes deletion_tombstones) (P2-M3-02)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from alberto.agents.bots.memory.ops_db import memory_ops_db_path
from alberto.core.config import Settings
from alberto.core.db import open_sqlite


def _iso_utc(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class RetentionManager:
    """Prunes expired completed memory_jobs and transient uploaded_files (tombstones permanent)."""

    def __init__(
        self,
        settings: Settings,
        *,
        completed_jobs_ttl_days: int = 30,
    ) -> None:
        self._settings = settings
        self._jobs_ttl_days = completed_jobs_ttl_days

    async def run_sweep(self, *, now_utc: datetime | None = None) -> dict[str, int]:
        now = now_utc or datetime.now(UTC)
        now_iso = _iso_utc(now)
        jobs_cutoff = _iso_utc(now - timedelta(days=self._jobs_ttl_days))

        pruned_jobs = 0
        queue_db = memory_ops_db_path(self._settings, "queue")
        if queue_db.exists():
            async with open_sqlite(queue_db, secure_file=True) as conn:
                await conn.execute("BEGIN IMMEDIATE;")
                try:
                    cur = await conn.execute(
                        """
                        DELETE FROM memory_jobs
                        WHERE status IN ('completed', 'completed_noop')
                          AND updated_at < ?
                        """,
                        (jobs_cutoff,),
                    )
                    pruned_jobs = cur.rowcount
                    await conn.execute("COMMIT;")
                except Exception:
                    if conn.in_transaction:
                        await conn.execute("ROLLBACK;")
                    raise

        pruned_files = 0
        auto_db = self._settings.control_db_path("automation")
        if auto_db.exists():
            async with open_sqlite(auto_db) as conn:
                async with conn.execute(
                    "SELECT id, storage_rel_path FROM uploaded_files "
                    "WHERE expires_at IS NOT NULL AND expires_at <= ?",
                    (now_iso,),
                ) as cur:
                    expired = [dict(r) for r in await cur.fetchall()]
                if expired:
                    await conn.execute("BEGIN IMMEDIATE;")
                    try:
                        for item in expired:
                            f_path = self._settings.files_dir / str(item["storage_rel_path"])
                            f_path.unlink(missing_ok=True)
                            await conn.execute(
                                "DELETE FROM uploaded_files WHERE id = ?", (item["id"],)
                            )
                            pruned_files += 1
                        await conn.execute("COMMIT;")
                    except Exception:
                        if conn.in_transaction:
                            await conn.execute("ROLLBACK;")
                        raise

        return {"pruned_jobs": pruned_jobs, "pruned_files": pruned_files}
