"""Deterministic GitHub provider harvester (0 LLM)."""

from __future__ import annotations

from alberto.harvest.providers.base import (
    HarvestContext,
    HarvestEdge,
    HarvestEntity,
    ProviderHarvester,
    ProviderHarvestResult,
    as_record_list,
)


class GitHubHarvester(ProviderHarvester):
    provider_id = "github"
    mode = "deterministic"
    default_interval_sec = 3600
    tools = ("list_repositories",)

    async def harvest(self, ctx: HarvestContext) -> ProviderHarvestResult:
        res = ProviderHarvestResult()
        repos = as_record_list(
            await ctx.call_tool("list_repositories", {}), "repositories", "items"
        )[:50]
        for repo in repos:
            full = str(repo.get("full_name") or repo.get("name") or "").strip()
            if not full:
                continue
            rkey = f"gh_repo:{full}"
            ent = HarvestEntity(
                key=rkey,
                entity_type="Repository",
                canonical_name=full,
                summary=str(repo.get("description") or "")[:200],
                properties={
                    "full_name": full,
                    "language": repo.get("language"),
                    "visibility": "private" if repo.get("private") else "public",
                    "default_branch": repo.get("default_branch"),
                    "url": repo.get("html_url"),
                },
                aliases={"gh_repo": full},
                item_key=f"repo:{full}",
            )
            res.entities.append(ent)
            res.item_shas[ent.item_key or rkey] = ent.content_sha()
            res.edges.append(
                HarvestEdge(
                    source_key="__owner__",
                    predicate="CONTRIBUTES_TO",
                    target_key=rkey,
                    statement=f"{ctx.owner_name} has GitHub repository {full}",
                )
            )
        res.errors = list(ctx.errors)
        res.auth_error = ctx.auth_error
        return res
