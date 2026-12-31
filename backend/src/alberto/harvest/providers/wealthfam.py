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


def _unwrap_wf(payload: object) -> tuple[dict[str, object], str | None]:
    """Unwrap WealthFam's `{provenance: {currencies: [...]}, data: {...}}` envelope."""
    if not isinstance(payload, dict):
        return {}, None
    prov = payload.get("provenance") if isinstance(payload.get("provenance"), dict) else {}
    cur_list = prov.get("currencies") if isinstance(prov, dict) else None
    currency = str(cur_list[0]) if isinstance(cur_list, list) and cur_list else None
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    return data, currency


def _to_float(val: object) -> float | None:
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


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

        nw_raw = await ctx.call_tool("get_net_worth_summary", {})
        nw, nw_cur = _unwrap_wf(nw_raw)
        if nw:
            dkey = f"wealthfam_summary:{ctx.agent_id}"
            ent = HarvestEntity(
                key=dkey,
                entity_type="IntegrationDigest",
                canonical_name="WealthFam Net Worth Summary",
                summary="Household net worth overview",
                properties={
                    "net_worth": _to_float(
                        nw.get("consolidated_net_worth")
                        or nw.get("net_worth")
                        or nw.get("total_net_worth")
                    ),
                    "total_assets": _to_float(
                        nw.get("consolidated_assets") or nw.get("total_assets")
                    ),
                    "total_liabilities": _to_float(
                        nw.get("consolidated_liabilities") or nw.get("total_liabilities")
                    ),
                    "currency": nw.get("currency") or nw_cur,
                    "as_of": now_iso,
                },
                aliases={"wealthfam_id": "net_worth_summary"},
                item_key="summary:net_worth",
            )
            res.entities.append(ent)
            res.item_shas[ent.item_key or dkey] = ent.content_sha()

        goals_data, goals_cur = _unwrap_wf(await ctx.call_tool("list_goals", {}))
        for g in as_record_list(goals_data, "goals", "items"):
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
                    "target_amount": _to_float(g.get("target_amount")),
                    "current_amount": _to_float(g.get("current_amount")),
                    "currency": g.get("currency") or goals_cur or nw_cur,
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

        bills_data, bills_cur = _unwrap_wf(await ctx.call_tool("list_recurring_bills", {}))
        for b in as_record_list(bills_data, "recurring_bills", "bills", "items"):
            bid = str(b.get("id") or "").strip()
            name = str(b.get("name") or b.get("title") or b.get("description") or bid).strip()
            if not name:
                continue
            bkey = f"wf_bill:{bid or slugify(name)}"
            amt = _to_float(b.get("amount"))
            ent = HarvestEntity(
                key=bkey,
                entity_type="RecurringBill",
                canonical_name=name,
                summary=str(b.get("category") or b.get("frequency") or "")[:200],
                properties={
                    "amount": abs(amt) if amt is not None else None,
                    "due_day": b.get("due_day"),
                    "currency": b.get("currency") or bills_cur or nw_cur,
                    "frequency": b.get("frequency"),
                    "next_due_date": b.get("next_due_date"),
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

        fd_data, fd_cur = _unwrap_wf(await ctx.call_tool("list_fixed_deposits", {}))
        for fd in as_record_list(fd_data, "fixed_deposits", "items"):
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
                    "amount": _to_float(fd.get("principal") or fd.get("amount")),
                    "interest_rate": _to_float(fd.get("interest_rate")),
                    "maturity_date": fd.get("maturity_date"),
                    "institution": fd.get("bank_name") or fd.get("institution"),
                    "currency": fd.get("currency") or fd_cur or nw_cur,
                },
                aliases={"wealthfam_id": f"fd:{fid or slugify(name)}"},
                item_key=f"fd:{fid or slugify(name)}",
            )
            res.entities.append(ent)
            res.item_shas[ent.item_key or fkey] = ent.content_sha()

        loans_data, loans_cur = _unwrap_wf(await ctx.call_tool("list_loans", {}))
        for ln in as_record_list(loans_data, "loans", "items"):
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
                    "amount": _to_float(ln.get("outstanding_amount") or ln.get("principal")),
                    "interest_rate": _to_float(ln.get("interest_rate")),
                    "institution": ln.get("lender") or ln.get("bank_name"),
                    "currency": ln.get("currency") or loans_cur or nw_cur,
                },
                aliases={"wealthfam_id": f"loan:{lid or slugify(name)}"},
                item_key=f"loan:{lid or slugify(name)}",
            )
            res.entities.append(ent)
            res.item_shas[ent.item_key or lkey] = ent.content_sha()

        res.errors = list(ctx.errors)
        res.auth_error = ctx.auth_error
        return res
