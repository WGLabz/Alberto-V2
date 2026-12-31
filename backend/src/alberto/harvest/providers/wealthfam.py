"""Deterministic WealthFam provider harvester (0 LLM)."""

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
from alberto.harvest.schemas import slugify


class WealthFamHarvester(ProviderHarvester):
    provider_id = "wealthfam"
    mode = "deterministic"
    default_interval_sec = 3600
    tools = (
        "get_net_worth_summary",
        "list_goals",
        "list_recurring_bills",
        "list_fixed_deposits",
        "list_loans",
    )

    async def harvest(self, ctx: HarvestContext) -> ProviderHarvestResult:
        res = ProviderHarvestResult()
        now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")

        nw = await ctx.call_tool("get_net_worth_summary", {})
        if isinstance(nw, dict) and nw:
            dkey = f"wealthfam_summary:{ctx.agent_id}"
            ent = HarvestEntity(
                key=dkey,
                entity_type="IntegrationDigest",
                canonical_name="WealthFam Net Worth Summary",
                summary="Household net worth overview",
                properties={
                    "net_worth": nw.get("net_worth") or nw.get("total_net_worth"),
                    "total_assets": nw.get("total_assets"),
                    "total_liabilities": nw.get("total_liabilities"),
                    "currency": nw.get("currency"),
                    "as_of": now_iso,
                },
                aliases={"wealthfam_id": "net_worth_summary"},
                item_key="summary:net_worth",
            )
            res.entities.append(ent)
            res.item_shas[ent.item_key or dkey] = ent.content_sha()

        for g in as_record_list(await ctx.call_tool("list_goals", {}), "goals", "items"):
            gid = str(g.get("id") or "").strip()
            name = str(g.get("name") or g.get("title") or gid).strip()
            if not name:
                continue
            gkey = f"wf_goal:{gid or slugify(name)}"
            ent = HarvestEntity(
                key=gkey,
                entity_type="FinancialGoal",
                canonical_name=name,
                properties={
                    "target_amount": g.get("target_amount"),
                    "current_amount": g.get("current_amount"),
                    "currency": g.get("currency"),
                },
                aliases={"wealthfam_id": f"goal:{gid or slugify(name)}"},
                item_key=f"goal:{gid or slugify(name)}",
            )
            res.entities.append(ent)
            res.item_shas[ent.item_key or gkey] = ent.content_sha()
            res.edges.append(
                HarvestEdge(
                    source_key="__owner__",
                    predicate="HAS_GOAL",
                    target_key=gkey,
                    statement=f"{ctx.owner_name} has financial goal '{name}'",
                )
            )

        for b in as_record_list(await ctx.call_tool("list_recurring_bills", {}), "bills", "items"):
            bid = str(b.get("id") or "").strip()
            name = str(b.get("name") or b.get("title") or bid).strip()
            if not name:
                continue
            bkey = f"wf_bill:{bid or slugify(name)}"
            ent = HarvestEntity(
                key=bkey,
                entity_type="RecurringBill",
                canonical_name=name,
                properties={
                    "amount": b.get("amount"),
                    "due_day": b.get("due_day"),
                    "currency": b.get("currency"),
                },
                aliases={"wealthfam_id": f"bill:{bid or slugify(name)}"},
                item_key=f"bill:{bid or slugify(name)}",
            )
            res.entities.append(ent)
            res.item_shas[ent.item_key or bkey] = ent.content_sha()
            res.edges.append(
                HarvestEdge(
                    source_key="__owner__",
                    predicate="PAYS",
                    target_key=bkey,
                    statement=f"{ctx.owner_name} pays recurring bill '{name}'",
                )
            )

        fd_raw = await ctx.call_tool("list_fixed_deposits", {})
        for fd in as_record_list(fd_raw, "fixed_deposits", "items"):
            fid = str(fd.get("id") or "").strip()
            name = str(fd.get("name") or fd.get("bank_name") or fid).strip()
            if not name:
                continue
            fkey = f"wf_fd:{fid or slugify(name)}"
            ent = HarvestEntity(
                key=fkey,
                entity_type="FixedDeposit",
                canonical_name=name,
                properties={
                    "amount": fd.get("principal") or fd.get("amount"),
                    "interest_rate": fd.get("interest_rate"),
                    "maturity_date": fd.get("maturity_date"),
                    "institution": fd.get("bank_name") or fd.get("institution"),
                },
                aliases={"wealthfam_id": f"fd:{fid or slugify(name)}"},
                item_key=f"fd:{fid or slugify(name)}",
            )
            res.entities.append(ent)
            res.item_shas[ent.item_key or fkey] = ent.content_sha()

        for ln in as_record_list(await ctx.call_tool("list_loans", {}), "loans", "items"):
            lid = str(ln.get("id") or "").strip()
            name = str(ln.get("name") or ln.get("lender") or lid).strip()
            if not name:
                continue
            lkey = f"wf_loan:{lid or slugify(name)}"
            ent = HarvestEntity(
                key=lkey,
                entity_type="Loan",
                canonical_name=name,
                properties={
                    "amount": ln.get("outstanding_amount") or ln.get("principal"),
                    "interest_rate": ln.get("interest_rate"),
                    "institution": ln.get("lender") or ln.get("bank_name"),
                },
                aliases={"wealthfam_id": f"loan:{lid or slugify(name)}"},
                item_key=f"loan:{lid or slugify(name)}",
            )
            res.entities.append(ent)
            res.item_shas[ent.item_key or lkey] = ent.content_sha()

        res.errors = list(ctx.errors)
        res.auth_error = ctx.auth_error
        return res
