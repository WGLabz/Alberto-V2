"""DurableJobProcessor: single-writer FIFO saga with pre-assigned ULIDs & crash recovery."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from alberto.agents.bots.memory.graph import GraphRepository
from alberto.agents.bots.memory.markdown import MarkdownManager
from alberto.agents.bots.memory.ops_db import (
    is_tombstoned,
    memory_ops_db_path,
    record_operation,
)
from alberto.agents.bots.memory.scrubber import SecretScrubber
from alberto.agents.bots.memory.vector import VectorRepository
from alberto.core.config import Settings
from alberto.core.db import open_sqlite
from alberto.core.ids import new_ulid


def _iso_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class DurableJobProcessor:
    """FIFO-per-ordering_key outbox processor (`extract -> markdown -> graph -> vector`)."""

    def __init__(
        self,
        *,
        settings: Settings,
        graph: GraphRepository,
        markdown: MarkdownManager,
        vector: VectorRepository,
    ) -> None:
        self._settings = settings
        self._graph = graph
        self._markdown = markdown
        self._vector = vector
        self._scrubber = SecretScrubber()

    async def recover_inflight_on_boot(self) -> int:
        """Reset stale 'in_progress' jobs to 'queued' so they resume from first unfinished step."""
        queue_db = memory_ops_db_path(self._settings, "queue")
        async with open_sqlite(queue_db, secure_file=True) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                cur = await conn.execute(
                    """
                    UPDATE memory_jobs
                    SET status = 'queued', lease_owner = NULL, lease_expires_at = NULL,
                        updated_at = ?
                    WHERE status = 'in_progress'
                    """,
                    (_iso_now(),),
                )
                await conn.execute("COMMIT;")
                return cur.rowcount
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise

    async def enqueue_capture(
        self,
        *,
        idempotency_key: str,
        ordering_key: str,
        scope: str,
        owner_id: str,
        actor: str,
        facts: list[dict[str, Any]],
        markdown_doc: dict[str, Any] | None = None,
        priority: int = 50,
    ) -> str:
        """Scrub secrets synchronously, then persist a durable job in memory_queue.db."""
        clean_facts: list[dict[str, Any]] = []
        for item in facts:
            scrub = self._scrubber.scrub(str(item.get("statement", "")))
            if scrub.blocked_entirely:
                await record_operation(
                    self._settings,
                    op_type="secret_blocked",
                    target_id=idempotency_key,
                    scope=scope,
                    owner_id=owner_id,
                    actor=actor,
                    metadata={"findings": list(scrub.findings)},
                )
                continue
            clean_facts.append({**item, "statement": scrub.scrubbed_text})

        job_id = new_ulid("job")
        now = _iso_now()
        payload = {
            "scope": scope,
            "owner_id": owner_id,
            "actor": actor,
            "facts": clean_facts,
            "markdown_doc": markdown_doc,
        }
        queue_db = memory_ops_db_path(self._settings, "queue")
        async with open_sqlite(queue_db, secure_file=True) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                async with conn.execute(
                    "SELECT job_id FROM memory_jobs WHERE idempotency_key = ?",
                    (idempotency_key,),
                ) as cur:
                    existing = await cur.fetchone()
                if existing is not None:
                    await conn.execute("COMMIT;")
                    return str(existing["job_id"])

                await conn.execute(
                    """
                    INSERT INTO memory_jobs(
                        job_id, job_type, idempotency_key, ordering_key, priority,
                        status, payload_json, next_run_at, created_at, updated_at
                    ) VALUES (?, 'capture_event', ?, ?, ?, 'queued', ?, ?, ?, ?)
                    """,
                    (
                        job_id,
                        idempotency_key,
                        ordering_key,
                        priority,
                        json.dumps(payload),
                        now,
                        now,
                        now,
                    ),
                )
                await conn.execute("COMMIT;")
                return job_id
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise

    async def process_next(
        self,
        *,
        crash_after_step: str | None = None,
    ) -> dict[str, Any] | None:
        """Claim and run the next FIFO runnable job; supports crash injection for fault tests."""
        queue_db = memory_ops_db_path(self._settings, "queue")
        async with open_sqlite(queue_db, secure_file=True) as conn:
            await conn.execute("BEGIN IMMEDIATE;")
            try:
                async with conn.execute(
                    """
                    SELECT * FROM memory_jobs
                    WHERE status IN ('queued', 'retry_scheduled')
                    ORDER BY priority ASC, created_at ASC
                    LIMIT 1
                    """
                ) as cur:
                    row = await cur.fetchone()
                if row is None:
                    await conn.execute("COMMIT;")
                    return None
                job = dict(row)
                await conn.execute(
                    "UPDATE memory_jobs SET status = 'in_progress', "
                    "attempt_count = attempt_count + 1, updated_at = ? WHERE job_id = ?",
                    (_iso_now(), job["job_id"]),
                )
                await conn.execute("COMMIT;")
            except Exception:
                if conn.in_transaction:
                    await conn.execute("ROLLBACK;")
                raise

        job_id = str(job["job_id"])
        payload = json.loads(str(job["payload_json"]))
        scope = str(payload["scope"])
        owner_id = str(payload["owner_id"])
        scope_key = f"{scope}:{owner_id}"

        # Step 1: extract_step — pre-assign deterministic ent_*/fct_* ULIDs once!
        if job["extract_step"] != "done":
            plan_facts: list[dict[str, Any]] = []
            for raw_f in payload.get("facts") or []:
                subj_name = str(raw_f["subject_name"])
                subj_type = str(raw_f.get("subject_type", "Project"))
                norm_key = f"{subj_type.lower()}:{'-'.join(subj_name.lower().split())}"
                existing_ent = self._graph.find_entity_by_normalized_key(
                    norm_key, scope=scope, owner_id=owner_id
                )
                subj_id = (
                    str(existing_ent["id"]) if existing_ent is not None else new_ulid("ent")
                )
                plan_facts.append(
                    {
                        "fact_id": new_ulid("fct"),
                        "subject_id": subj_id,
                        "subject_name": subj_name,
                        "subject_type": subj_type,
                        "predicate": str(raw_f["predicate"]),
                        "statement": str(raw_f["statement"]),
                        "value_json": str(raw_f.get("value_json", "")),
                        "source_tier": int(raw_f.get("source_tier", 3)),
                        "confidence": float(raw_f.get("confidence", 0.9)),
                    }
                )
            plan = {"facts": plan_facts, "markdown_doc": payload.get("markdown_doc")}
            await self._update_step(
                job_id,
                extract_step="done",
                extracted_plan_json=json.dumps(plan),
            )
            if crash_after_step == "extract":
                raise RuntimeError("Simulated SIGKILL after extract_step")
        else:
            plan = json.loads(str(job["extracted_plan_json"]))

        # Step 2: markdown_step
        if job["markdown_step"] != "done":
            md_spec = plan.get("markdown_doc")
            if isinstance(md_spec, dict):
                self._markdown.write_document(
                    rel_path=str(md_spec["rel_path"]),
                    title=str(md_spec["title"]),
                    scope=scope,
                    owner_id=owner_id,
                    body=str(md_spec["body"]),
                    doc_id=md_spec.get("doc_id"),
                    fact_refs=[str(f["fact_id"]) for f in plan["facts"]],
                )
            await self._update_step(job_id, markdown_step="done")
            if crash_after_step == "markdown":
                raise RuntimeError("Simulated SIGKILL after markdown_step")

        # Step 3: graph_step (idempotent MERGE using pre-assigned ULIDs!)
        if job["graph_step"] != "done":
            for pf in plan["facts"]:
                if await is_tombstoned(self._settings, target_id=str(pf["fact_id"])):
                    continue
                await self._graph.upsert_entity(
                    entity_id=str(pf["subject_id"]),
                    entity_type=str(pf["subject_type"]),
                    canonical_name=str(pf["subject_name"]),
                    scope=scope,
                    owner_id=owner_id,
                )
                await self._graph.upsert_fact(
                    fact_id=str(pf["fact_id"]),
                    predicate=str(pf["predicate"]),
                    subject_id=str(pf["subject_id"]),
                    statement=str(pf["statement"]),
                    value_json=str(pf["value_json"]),
                    scope=scope,
                    owner_id=owner_id,
                    source_tier=int(pf["source_tier"]),
                    confidence=float(pf["confidence"]),
                )
            await self._update_step(job_id, graph_step="done")
            if crash_after_step == "graph":
                raise RuntimeError("Simulated SIGKILL after graph_step")

        # Step 4: vector_step (idempotent upsert by deterministic vec_fct_<id>)
        if job["vector_step"] != "done":
            for pf in plan["facts"]:
                fid = str(pf["fact_id"])
                if await is_tombstoned(self._settings, target_id=fid):
                    continue
                await self._vector.upsert(
                    vec_id=f"vec_{fid}",
                    source_id=fid,
                    source_kind="fact",
                    scope_key=scope_key,
                    document_text=str(pf["statement"]),
                    metadata={
                        "source_tier": int(pf["source_tier"]),
                        "confidence": float(pf["confidence"]),
                        "status": "active",
                    },
                )
            await self._update_step(job_id, vector_step="done", status="completed")

        return {
            "job_id": job_id,
            "status": "completed",
            "fact_ids": [f["fact_id"] for f in plan["facts"]],
        }

    async def _update_step(self, job_id: str, **fields: Any) -> None:
        fields["updated_at"] = _iso_now()
        assignments = ", ".join(f"{k} = ?" for k in fields)
        values = [*fields.values(), job_id]
        queue_db = memory_ops_db_path(self._settings, "queue")
        async with open_sqlite(queue_db, secure_file=True) as conn:
            await conn.execute(
                f"UPDATE memory_jobs SET {assignments} WHERE job_id = ?",  # noqa: S608
                values,
            )
