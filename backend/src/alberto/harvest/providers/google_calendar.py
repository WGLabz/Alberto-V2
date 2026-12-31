"""Deterministic Google Calendar provider harvester (0 LLM).

Attaches a sorted `upcoming_events` array directly as a property on the Calendar
`Integration` node (linked via `Person --[USES_INTEGRATION]--> Integration`).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from alberto.harvest.providers.base import (
    HarvestContext,
    HarvestEdge,
    HarvestEntity,
    ProviderHarvester,
    ProviderHarvestResult,
)

_MAX_UPCOMING_EVENTS = 25


def _format_event_entry(
    *,
    start_s: str,
    title: str,
    location: str | None,
    cal_name: str,
    multi_cal: bool,
) -> str:
    when = start_s.replace("T", " ")[:16] if start_s else "TBD"
    parts = [f"{when} — {title}"]
    if location:
        parts.append(f"@ {location.strip()[:80]}")
    if multi_cal and cal_name:
        parts.append(f"({cal_name})")
    return " ".join(parts)


class GoogleCalendarHarvester(ProviderHarvester):
    provider_id = "google_calendar"
    mode = "deterministic"
    default_interval_sec = 900
    tools = ("list_calendars", "list_events")

    async def harvest(self, ctx: HarvestContext) -> ProviderHarvestResult:
        res = ProviderHarvestResult()
        now = datetime.now(UTC)
        now_iso = now.isoformat().replace("+00:00", "Z")
        time_min = now_iso
        time_max = (now + timedelta(days=14)).isoformat().replace("+00:00", "Z")

        cals = await ctx.call_paginated_list("list_calendars", list_key="items")
        cal_ids: list[tuple[str, str]] = []
        for c in cals[:5]:
            cid = str(c.get("id") or "").strip()
            if cid:
                cal_ids.append((cid, str(c.get("summary") or cid)))
        if not cal_ids:
            cal_ids = [("primary", "Primary Calendar")]

        multi_cal = len(cal_ids) > 1
        collected: list[tuple[str, str]] = []
        seen_ids: set[str] = set()

        for cal_id, cal_name in cal_ids:
            events = await ctx.call_paginated_list(
                "list_events",
                list_key="items",
                base_args={
                    "calendarId": cal_id,
                    "timeMin": time_min,
                    "timeMax": time_max,
                    "singleEvents": True,
                    "orderBy": "startTime",
                    "maxResults": 50,
                },
                cursor_key="nextPageToken",
                cursor_arg="pageToken",
            )
            for ev in events:
                eid = str(ev.get("id") or "").strip()
                title = str(ev.get("summary") or "").strip()
                if not eid or not title or eid in seen_ids:
                    continue
                if str(ev.get("status") or "").lower() == "cancelled":
                    continue
                seen_ids.add(eid)
                start = ev.get("start") or {}
                start_s = str(start.get("dateTime") or start.get("date") or "")
                loc = str(ev.get("location") or "").strip() or None
                entry = _format_event_entry(
                    start_s=start_s,
                    title=title,
                    location=loc,
                    cal_name=cal_name,
                    multi_cal=multi_cal,
                )
                collected.append((start_s, entry))

        collected.sort(key=lambda pair: pair[0])
        upcoming = [entry for _, entry in collected[:_MAX_UPCOMING_EVENTS]]
        cal_names = [name for _, name in cal_ids]

        cal_label = ctx.integration_name or "Google Calendar"
        int_ent = HarvestEntity(
            key="__integration__",
            entity_type="Integration",
            canonical_name=cal_label,
            summary=f"{len(upcoming)} upcoming event(s) in next 14 days",
            properties={
                "provider_id": "google_calendar",
                "agent_id": ctx.agent_id,
                "integration_id": ctx.integration_id,
                "calendars": cal_names,
                "upcoming_events": upcoming,
                "upcoming_events_count": len(upcoming),
                "synced_at": now_iso,
            },
            aliases={"integration_id": ctx.integration_id},
            item_key=f"calendar_upcoming:{ctx.agent_id}",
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
