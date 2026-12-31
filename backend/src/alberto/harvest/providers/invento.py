"""Deterministic Invento provider harvester (0 LLM)."""

from __future__ import annotations

from alberto.harvest.providers.base import (
    HarvestContext,
    HarvestEdge,
    HarvestEntity,
    ProviderHarvester,
    ProviderHarvestResult,
    as_record_list,
)
from alberto.harvest.schemas import slugify


class InventoHarvester(ProviderHarvester):
    provider_id = "invento"
    mode = "deterministic"
    default_interval_sec = 3600
    tools = ("list_boxes", "list_projects", "list_vendors")

    async def harvest(self, ctx: HarvestContext) -> ProviderHarvestResult:
        res = ProviderHarvestResult()

        for box in as_record_list(await ctx.call_tool("list_boxes", {}), "boxes", "items"):
            bid = str(box.get("id") or box.get("box_id") or "").strip()
            name = str(box.get("name") or box.get("label") or bid).strip()
            if not name:
                continue
            bkey = f"invento_box:{bid or slugify(name)}"
            ent = HarvestEntity(
                key=bkey,
                entity_type="StorageBox",
                canonical_name=name,
                summary=str(box.get("description") or "Invento storage box")[:200],
                properties={
                    "location": box.get("location"),
                    "category": box.get("category"),
                    "item_count": box.get("component_count") or box.get("item_count"),
                    "label": box.get("label"),
                },
                aliases={"invento_box": bid or slugify(name)},
                item_key=f"box:{bid or slugify(name)}",
            )
            res.entities.append(ent)
            res.item_shas[ent.item_key or bkey] = ent.content_sha()

        for proj in as_record_list(await ctx.call_tool("list_projects", {}), "projects", "items"):
            pid = str(proj.get("id") or proj.get("project_id") or "").strip()
            name = str(proj.get("name") or pid).strip()
            if not name:
                continue
            pkey = f"invento_proj:{pid or slugify(name)}"
            ent = HarvestEntity(
                key=pkey,
                entity_type="Project",
                canonical_name=name,
                summary=str(proj.get("description") or "Invento electronics project")[:200],
                properties={"status": proj.get("status"), "category": "electronics"},
                aliases={"invento_project": pid or slugify(name)},
                item_key=f"project:{pid or slugify(name)}",
            )
            res.entities.append(ent)
            res.item_shas[ent.item_key or pkey] = ent.content_sha()
            res.edges.append(
                HarvestEdge(
                    source_key="__owner__",
                    predicate="WORKS_ON",
                    target_key=pkey,
                    statement=f"{ctx.owner_name} works on project '{name}'",
                )
            )

        for vend in as_record_list(await ctx.call_tool("list_vendors", {}), "vendors", "items"):
            vid = str(vend.get("id") or "").strip()
            name = str(vend.get("name") or vid).strip()
            if not name:
                continue
            vkey = f"invento_vendor:{vid or slugify(name)}"
            ent = HarvestEntity(
                key=vkey,
                entity_type="Vendor",
                canonical_name=name,
                summary="Component supplier",
                properties={"website": vend.get("website") or vend.get("url")},
                aliases={"invento_vendor": vid or slugify(name)},
                item_key=f"vendor:{vid or slugify(name)}",
            )
            res.entities.append(ent)
            res.item_shas[ent.item_key or vkey] = ent.content_sha()

        res.errors = list(ctx.errors)
        res.auth_error = ctx.auth_error
        return res
