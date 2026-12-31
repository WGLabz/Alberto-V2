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
            bid = str(box.get("box_id") or box.get("id") or "").strip()
            name = str(
                box.get("box_label")
                or box.get("name")
                or box.get("label")
                or box.get("box_code")
                or bid
            ).strip()
            if not name:
                continue
            bkey = f"invento_box:{bid or slugify(name)}"
            box_summary = str(
                box.get("description") or f"Storage box {box.get('box_code') or ''}"
            ).strip()[:200]
            ent = HarvestEntity(
                key=bkey,
                entity_type="StorageBox",
                canonical_name=name,
                summary=box_summary,
                properties={
                    "location": box.get("location"),
                    "category": box.get("category"),
                    "item_count": box.get("component_count")
                    if box.get("component_count") is not None
                    else box.get("item_count"),
                    "label": box.get("box_code") or box.get("label"),
                    "box_size": box.get("box_size"),
                },
                aliases={"invento_box": bid or slugify(name)},
                item_key=f"box:{bid or slugify(name)}",
            )
            res.entities.append(ent)
            res.item_shas[ent.item_key or bkey] = ent.content_sha()

        for proj in as_record_list(await ctx.call_tool("list_projects", {}), "projects", "items"):
            pid = str(proj.get("project_id") or proj.get("id") or "").strip()
            name = str(proj.get("project_name") or proj.get("name") or pid).strip()
            if not name:
                continue
            pkey = f"invento_proj:{pid or slugify(name)}"
            ent = HarvestEntity(
                key=pkey,
                entity_type="Project",
                canonical_name=name,
                summary=str(proj.get("description") or "Invento electronics project").strip()[:200],
                properties={
                    "status": proj.get("status"),
                    "category": "electronics",
                    "owner": ctx.owner_name,
                    "repository_url": proj.get("git_repository") or proj.get("repository_url"),
                    "start_date": proj.get("start_date"),
                    "end_date": proj.get("end_date"),
                },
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
            vid = str(vend.get("vendor_id") or vend.get("id") or "").strip()
            name = str(vend.get("vendor_name") or vend.get("name") or vid).strip()
            if not name:
                continue
            vkey = f"invento_vendor:{vid or slugify(name)}"
            ent = HarvestEntity(
                key=vkey,
                entity_type="Vendor",
                canonical_name=name,
                summary="Component supplier",
                properties={
                    "website": vend.get("website") or vend.get("url"),
                    "contact": vend.get("contact_email") or vend.get("phone_number"),
                    "order_count": vend.get("order_count"),
                    "total_spent": vend.get("total_spent"),
                },
                aliases={"invento_vendor": vid or slugify(name)},
                item_key=f"vendor:{vid or slugify(name)}",
            )
            res.entities.append(ent)
            res.item_shas[ent.item_key or vkey] = ent.content_sha()

        res.errors = list(ctx.errors)
        res.auth_error = ctx.auth_error
        return res
