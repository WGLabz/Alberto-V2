"""OOB Admin Agent MCP stdio server for Alberto v2 system & infra introspection.

When ALBERTO_HUB_URL + ALBERTO_HUB_TOKEN are set (normal worker runtime), reads proxy
through Hub's /internal/admin/inventory endpoint so live worker/minion/reranker state
is returned directly from the Hub process without direct SQLite access from the bot.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from alberto.core.config import Settings
from alberto.stores.registry import (
    list_agents as repo_list_agents,
)
from alberto.stores.registry import (
    list_helpers as repo_list_helpers,
)
from alberto.stores.registry import (
    list_llm_endpoints as repo_list_llm_endpoints,
)


def build_admin_mcp_server(
    data_dir: Path,
    *,
    hub_url: str | None = None,
    hub_token: str | None = None,
) -> MCPServer:
    """Create an MCPServer exposing read-only Alberto system/infra inspection tools."""
    cfg = Settings(data_dir=data_dir)
    resolved_hub_url = (hub_url or os.environ.get("ALBERTO_HUB_URL") or "").rstrip("/")
    resolved_hub_token = hub_token or os.environ.get("ALBERTO_HUB_TOKEN") or ""
    use_hub_proxy = bool(resolved_hub_url and resolved_hub_token)

    async def _fetch_inventory() -> dict[str, Any]:
        if use_hub_proxy:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    f"{resolved_hub_url}/internal/admin/inventory",
                    headers={"Authorization": f"Bearer {resolved_hub_token}"},
                )
                resp.raise_for_status()
                return dict(resp.json())

        # Standalone fallback (unit tests without running Hub)
        rows = await repo_list_agents(cfg)
        master_row = next((r for r in rows if r.get("role") == "master"), None)
        minion_rows = [r for r in rows if r.get("category") == "minion"]
        scout_rows = [r for r in rows if r.get("category") == "scout"]
        bot_rows = [
            r
            for r in rows
            if r.get("role") == "specialist" and r.get("category") not in ("minion", "scout")
        ]
        helpers = [
            {
                "id": str(h["id"]),
                "name": str(h["name"]),
                "summary": str(h.get("summary") or ""),
                "builtin": bool(h.get("builtin")),
            }
            for h in await repo_list_helpers(settings=cfg)
        ]
        endpoints = [
            {
                "id": str(ep["id"]),
                "name": str(ep.get("name") or ep["id"]),
                "provider_type": str(ep.get("provider_type") or ""),
                "base_url": str(ep.get("base_url") or ""),
                "default_model": str(ep.get("default_model") or ""),
                "is_default": bool(ep.get("is_default")),
                "enabled": bool(ep.get("enabled", True)),
            }
            for ep in await repo_list_llm_endpoints(cfg)
        ]
        total_master = 1 if master_row is not None else 0
        return {
            "summary": {
                "master_status": "offline",
                "total_agents": total_master + len(bot_rows) + len(minion_rows) + len(scout_rows),
                "total_master": total_master,
                "total_bots": len(bot_rows),
                "total_minions": len(minion_rows),
                "total_scouts": len(scout_rows),
                "total_helpers": len(helpers),
                "total_llm_endpoints": len(endpoints),
            },
            "master": master_row,
            "bots": bot_rows,
            "minions": minion_rows,
            "scouts": scout_rows,
            "helpers": helpers,
            "llm_endpoints": endpoints,
            "memory": {
                "reranker": {
                    "enabled": bool(cfg.memory_rerank_enabled),
                    "base_url": cfg.default_llm_base_url,
                    "model_name": cfg.memory_rerank_model,
                    "top_k": cfg.memory_rerank_top_k,
                },
                "embedding_model": cfg.memory_embedding_model,
                "embedding_dimensions": cfg.memory_embedding_dimensions,
            },
            "runtime": {
                "lazy_boot_specialists": bool(cfg.lazy_boot_specialists),
                "worker_idle_reap_sec": int(cfg.worker_idle_reap_sec),
                "deno_available": False,
            },
        }

    server = MCPServer("admin-mcp")

    @server.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False))
    async def get_memory_config() -> str:
        """Return Memory config: reranker status/model, embeddings, and runtime settings."""
        inv = await _fetch_inventory()
        return json.dumps(
            {"memory": inv.get("memory", {}), "runtime": inv.get("runtime", {})},
            sort_keys=True,
        )

    @server.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False))
    async def get_system_inventory(kind: str = "all") -> str:
        """Return live Alberto inventory and counts (kind: all, bots, minions, scouts, helpers)."""
        inv = await _fetch_inventory()
        normalized = kind.strip().lower() or "all"
        if normalized == "bots":
            payload: dict[str, Any] = {
                "count": len(inv.get("bots", [])),
                "bots": inv.get("bots", []),
            }
        elif normalized == "minions":
            payload = {
                "count": len(inv.get("minions", [])),
                "minions": inv.get("minions", []),
            }
        elif normalized == "scouts":
            payload = {
                "count": len(inv.get("scouts", [])),
                "scouts": inv.get("scouts", []),
            }
        elif normalized == "helpers":
            payload = {
                "count": len(inv.get("helpers", [])),
                "helpers": inv.get("helpers", []),
                "deno_available": inv.get("runtime", {}).get("deno_available", False),
            }
        elif normalized == "maintenance":
            payload = {
                "maintenance": inv.get("maintenance", {}),
                "runtime": inv.get("runtime", {}),
                "harvest": inv.get("harvest", {}),
                "learning": inv.get("learning", {}),
            }
        elif normalized == "harvest":
            payload = {"harvest": inv.get("harvest", {})}
        elif normalized == "learning":
            payload = {"learning": inv.get("learning", {})}
        else:
            payload = {
                "summary": inv.get("summary", {}),
                "master": inv.get("master"),
                "bots": inv.get("bots", []),
                "minions": inv.get("minions", []),
                "scouts": inv.get("scouts", []),
                "helpers": inv.get("helpers", []),
                "runtime": inv.get("runtime", {}),
                "maintenance": inv.get("maintenance", {}),
                "harvest": inv.get("harvest", {}),
                "learning": inv.get("learning", {}),
            }
        return json.dumps(payload, sort_keys=True)

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False))
    async def check_mcp_drift(integration_id: str = "") -> str:
        """Run live MCP tool drift check across all integrations (or one integration_id)."""
        if not use_hub_proxy:
            return json.dumps({"error": "Hub proxy unavailable for MCP drift checks"})
        body: dict[str, Any] = {}
        if integration_id.strip():
            body["integration_id"] = integration_id.strip()
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                f"{resolved_hub_url}/internal/admin/mcp-drift/check",
                headers={"Authorization": f"Bearer {resolved_hub_token}"},
                json=body,
            )
            resp.raise_for_status()
            return json.dumps(resp.json(), sort_keys=True)

    @server.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False))
    async def get_harvest_details(run_id: str = "", limit: int = 5) -> str:
        """Return Memory Harvest status, recipes, recent runs, conflicts, or one run's step tree."""
        if not use_hub_proxy:
            return json.dumps({"error": "Hub proxy unavailable for Memory Harvest details"})
        url = (
            f"{resolved_hub_url}/internal/admin/harvest/runs/{run_id.strip()}"
            if run_id.strip()
            else f"{resolved_hub_url}/internal/admin/harvest/status"
        )
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(
                url,
                headers={"Authorization": f"Bearer {resolved_hub_token}"},
                params={"limit": max(1, min(int(limit), 25))} if not run_id.strip() else None,
            )
            resp.raise_for_status()
            return json.dumps(resp.json(), sort_keys=True)

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False))
    async def summon_harvest(agent_id: str = "", dry_run: bool = False) -> str:
        """Trigger an on-demand Memory Harvest sweep across all integrations or one agent_id."""
        if not use_hub_proxy:
            return json.dumps({"error": "Hub proxy unavailable to summon Memory Harvest"})
        body: dict[str, Any] = {"dry_run": bool(dry_run)}
        if agent_id.strip():
            body["agent_id"] = agent_id.strip()
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(
                f"{resolved_hub_url}/internal/admin/harvest/run",
                headers={"Authorization": f"Bearer {resolved_hub_token}"},
                json=body,
            )
            resp.raise_for_status()
            return json.dumps(resp.json(), sort_keys=True)

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True))
    async def rebuild_harvest(agent_id: str = "") -> str:
        """Purge non-locked harvested data & delta cache, then run a fresh sweep (HITL-gated)."""
        if not use_hub_proxy:
            return json.dumps({"error": "Hub proxy unavailable to rebuild Memory Harvest"})
        body: dict[str, Any] = {}
        if agent_id.strip():
            body["agent_id"] = agent_id.strip()
        async with httpx.AsyncClient(timeout=180.0) as client:
            resp = await client.post(
                f"{resolved_hub_url}/internal/admin/harvest/rebuild",
                headers={"Authorization": f"Bearer {resolved_hub_token}"},
                json=body,
            )
            resp.raise_for_status()
            return json.dumps(resp.json(), sort_keys=True)

    @server.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False))
    async def list_llm_endpoints() -> str:
        """Return sanitized LLM endpoints and per-agent/per-minion model assignments."""
        inv = await _fetch_inventory()
        assignments: list[dict[str, Any]] = []
        master = inv.get("master")
        if isinstance(master, dict):
            assignments.append(
                {
                    "id": master.get("id"),
                    "name": master.get("name"),
                    "role": "master",
                    "llm_endpoint_id": master.get("llm_endpoint_id"),
                    "model_name": master.get("model_name"),
                }
            )
        for group_name in ("bots", "minions", "scouts"):
            for item in inv.get(group_name, []):
                assignments.append(
                    {
                        "id": item.get("id"),
                        "name": item.get("name"),
                        "category": item.get("category"),
                        "llm_endpoint_id": item.get("llm_endpoint_id"),
                        "model_name": item.get("model_name"),
                    }
                )
        return json.dumps(
            {
                "llm_endpoints": inv.get("llm_endpoints", []),
                "agent_models": assignments,
            },
            sort_keys=True,
        )

    return server


def main() -> int:
    parser = argparse.ArgumentParser(description="Alberto v2 OOB admin-mcp stdio server")
    parser.add_argument(
        "--data-dir",
        default=os.environ.get("ALBERTO_DATA_DIR", "./data"),
    )
    parser.add_argument(
        "--hub-url",
        default=os.environ.get("ALBERTO_HUB_URL", ""),
    )
    args = parser.parse_args()
    server = build_admin_mcp_server(
        Path(args.data_dir),
        hub_url=args.hub_url or None,
    )
    server.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
