"""Deterministic CalDAV / IMAP provider harvester (0 LLM)."""

from __future__ import annotations

from datetime import UTC, datetime

from alberto.harvest.providers.base import (
    HarvestContext,
    HarvestEdge,
    HarvestEntity,
    ProviderHarvester,
    ProviderHarvestResult,
    as_record_list,
)

_MAX_UPCOMING_EVENTS = 25


class CalDavImapHarvester(ProviderHarvester):
    provider_id = "caldav_imap"
    mode = "deterministic"
    default_interval_sec = 1800
    tools = ("list_events",)

    async def harvest(self, ctx: HarvestContext) -> ProviderHarvestResult:
        res = ProviderHarvestResult()
        now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        collected: list[tuple[str, str]] = []

        for ev in as_record_list(await ctx.call_tool("list_events", {}), "events", "items")[:50]:
            title = str(ev.get("summary") or ev.get("title") or "").strip()
            if not title:
                continue
            start_s = str(ev.get("start") or "")
            loc = str(ev.get("location") or "").strip()
            when = start_s.replace("T", " ")[:16] if start_s else "TBD"
            entry = f"{when} — {title}" + (f" @ {loc[:80]}" if loc else "")
            collected.append((start_s, entry))

        collected.sort(key=lambda pair: pair[0])
        upcoming = [entry for _, entry in collected[:_MAX_UPCOMING_EVENTS]]

        cal_label = ctx.integration_name or "CalDAV Calendar"
        int_ent = HarvestEntity(
            key="__integration__",
            entity_type="Integration",
            canonical_name=cal_label,
            summary=f"{len(upcoming)} upcoming event(s)",
            properties={
                "provider_id": "caldav_imap",
                "agent_id": ctx.agent_id,
                "integration_id": ctx.integration_id,
                "upcoming_events": upcoming,
                "upcoming_events_count": len(upcoming),
                "synced_at": now_iso,
            },
            aliases={"integration_id": ctx.integration_id},
            item_key=f"caldav_upcoming:{ctx.agent_id}",
        )
        res.entities.append(int_ent)
        res.item_shas[int_ent.item_key or "__integration__"] = int_ent.content_sha()
        res.edges.append(
            HarvestEdge(
                source_key="__owner__",
                predicate="USES_INTEGRATION",
                target_key="__integration__",
                statement=f"{ctx.owner_name} uses {cal_label} ({len(upcoming)} upcoming)",
            )
        )
        res.errors = list(ctx.errors)
        res.auth_error = ctx.auth_error
        return res
