"""Deterministic Notion provider harvester (0 LLM)."""

from __future__ import annotations

from alberto.harvest.providers.base import (
    HarvestContext,
    HarvestEdge,
    HarvestEntity,
    ProviderHarvester,
    ProviderHarvestResult,
    as_record_list,
)


class NotionHarvester(ProviderHarvester):
    provider_id = "notion"
    mode = "deterministic"
    default_interval_sec = 3600
    tools = ("search",)

    async def harvest(self, ctx: HarvestContext) -> ProviderHarvestResult:
        res = ProviderHarvestResult()
        pages = as_record_list(
            await ctx.call_tool("search", {"page_size": 25}), "results", "items"
        )
        for page in pages:
            pid = str(page.get("id") or "").strip()
            title = str(page.get("title") or page.get("name") or "").strip()
            if not pid or not title:
                continue
            nkey = f"notion:{pid}"
            ent = HarvestEntity(
                key=nkey,
                entity_type="Document",
                canonical_name=title,
                properties={
                    "url": page.get("url"),
                    "modified_time": page.get("last_edited_time"),
                    "source_system": "notion",
                },
                aliases={"notion_page": pid},
                item_key=f"page:{pid}",
            )
            res.entities.append(ent)
            res.item_shas[ent.item_key or nkey] = ent.content_sha()
            res.edges.append(
                HarvestEdge(
                    source_key="__owner__",
                    predicate="NOTES_IN",
                    target_key=nkey,
                    statement=f"{ctx.owner_name} has Notion page '{title}'",
                )
            )
        res.errors = list(ctx.errors)
        res.auth_error = ctx.auth_error
        return res
