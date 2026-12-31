"""Daily midnight reverse-vetting: anti-drift reconciliation against source integrations (0 LLM).

Holds `pipeline._run_lock` while active so harvesting and vetting can never overlap or collide.
"""

from __future__ import annotations

import time
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from alberto.agents.bots.memory.graph import GraphRepository
from alberto.core.ids import new_ulid
from alberto.harvest.pipeline import HarvestPipeline
from alberto.stores import harvest as store


async def run_reverse_vetting(
    *,
    automation_db: Path,
    graph: GraphRepository,
    pipeline: HarvestPipeline,
    local_date_str: str | None = None,
    vector: Any | None = None,
) -> dict[str, Any]:
    """Deterministically vet harvested entities against active `harvest_items` (blocks harvest)."""
    if pipeline.is_running:
        return {"status": "busy"}

    async with pipeline._run_lock:  # noqa: SLF001
        t0 = time.perf_counter()
        now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        run_id = new_ulid("hrun")
        await store.create_run(automation_db, run_id=run_id, trigger="schedule", started_at=now_iso)

        try:
            active_by_agent = await store.list_active_item_keys_by_agent(automation_db)
            aliases = graph.list_item_provenance_aliases()

            checked = 0
            stale_entities: set[str] = set()
            facts_closed = 0
            closed_pairs: set[tuple[str, str]] = set()

            for alias in aliases:
                aid = alias["agent_id"]
                ikey = alias["item_key"]
                eid = alias["entity_id"]
                # Only vet integrations with a healthy active item set (never prune offline bots)
                active_keys = active_by_agent.get(aid)
                if not active_keys:
                    continue
                checked += 1
                pair = (eid, aid)
                if ikey not in active_keys and pair not in closed_pairs:
                    closed_ids = graph.close_stale_harvested_facts_for_entity(
                        eid, now_iso=now_iso, agent_id=aid
                    )
                    if closed_ids:
                        stale_entities.add(eid)
                        facts_closed += len(closed_ids)
                        if vector is not None:
                            for fid in closed_ids:
                                with suppress(Exception):
                                    await vector.delete_by_source_id(fid)
                    graph.delete_item_provenance_alias(
                        agent_id=aid,
                        item_key=ikey,
                        scope=alias["scope"],
                        owner_id=alias["owner_id"],
                    )
                    closed_pairs.add(pair)

            dur_ms = int(round((time.perf_counter() - t0) * 1000.0))
            summary = (
                f"vetting: checked {checked} items across {len(active_by_agent)} integrations, "
                f"closed {facts_closed} stale facts on {len(stale_entities)} entities"
            )
            await store.finish_run(
                automation_db,
                run_id=run_id,
                status="ok",
                duration_ms=dur_ms,
                counts={"items_seen": checked, "removed": facts_closed},
                memory_decision=summary,
            )
            if local_date_str:
                await store.set_harvest_settings(automation_db, {"last_vet_date": local_date_str})
            return {
                "run_id": run_id,
                "status": "ok",
                "checked": checked,
                "stale_entities": len(stale_entities),
                "facts_closed": facts_closed,
                "duration_ms": dur_ms,
            }
        except Exception as exc:  # noqa: BLE001
            dur_ms = int(round((time.perf_counter() - t0) * 1000.0))
            await store.finish_run(
                automation_db,
                run_id=run_id,
                status="failed",
                duration_ms=dur_ms,
                error=f"{type(exc).__name__}: {exc}",
            )
            return {"run_id": run_id, "status": "failed", "error": str(exc)}
