"""Shared helpers-mcp stdio server exposing Deno JS helpers to Butler & Bots (P4-01)."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from alberto.agents.helpers import JSHelperRunner
from alberto.core.config import Settings
from alberto.stores.registry import get_helper, list_helpers


def build_helpers_mcp_server(
    data_dir: Path,
    *,
    runner: JSHelperRunner | None = None,
    hub_url: str | None = None,
    hub_token: str | None = None,
) -> MCPServer:
    """Create an MCPServer exposing list_helpers and run_helper (via Hub HTTP or local DB)."""
    cfg = Settings(data_dir=data_dir)
    js_runner = runner or JSHelperRunner()
    eff_hub_url = (hub_url or os.environ.get("ALBERTO_HUB_URL", "")).strip().rstrip("/")
    eff_hub_token = (hub_token or os.environ.get("ALBERTO_HUB_TOKEN", "")).strip()
    use_hub = bool(eff_hub_url and eff_hub_token)
    hub_headers = {"Authorization": f"Bearer {eff_hub_token}"} if eff_hub_token else {}
    server = MCPServer("helpers-mcp")

    @server.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False))
    async def list_helpers_tool() -> str:
        """List available deterministic JS helpers (id, name, summary, input_schema)."""
        if use_hub:
            async with httpx.AsyncClient(timeout=10.0) as cli:
                resp = await cli.get(f"{eff_hub_url}/internal/helpers", headers=hub_headers)
                resp.raise_for_status()
                return json.dumps(resp.json())

        rows = await list_helpers(settings=cfg)
        catalog = [
            {
                "id": h["id"],
                "name": h["name"],
                "summary": h["summary"],
                "builtin": h["builtin"],
                "input_schema": h["input_schema"],
            }
            for h in rows
        ]
        return json.dumps({"helpers": catalog, "deno_available": js_runner.is_available})

    @server.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False))
    async def run_helper(helper_id: str, input_json: str = "{}") -> str:
        """Run a registered deterministic JS helper in a zero-permission Deno sandbox."""
        try:
            payload: Any = json.loads(input_json) if input_json.strip() else {}
            if not isinstance(payload, dict):
                payload = {"value": payload}
        except json.JSONDecodeError as exc:
            return json.dumps(
                {
                    "ok": False,
                    "helper_id": helper_id,
                    "output": None,
                    "duration_ms": 0.0,
                    "error": f"Invalid input_json: {exc}",
                }
            )

        if use_hub:
            async with httpx.AsyncClient(timeout=15.0) as cli:
                resp = await cli.post(
                    f"{eff_hub_url}/internal/helpers/{helper_id}/run",
                    headers=hub_headers,
                    json=payload,
                )
                resp.raise_for_status()
                return json.dumps(resp.json())

        helper = await get_helper(helper_id, settings=cfg)
        if helper is None:
            return json.dumps(
                {
                    "ok": False,
                    "helper_id": helper_id,
                    "output": None,
                    "duration_ms": 0.0,
                    "error": f"Helper not found: {helper_id}",
                }
            )

        res = await js_runner.execute(
            helper_id=helper_id,
            code_source=helper["code_source"],
            payload=payload,
        )
        return res.model_dump_json()

    return server


def main() -> int:
    parser = argparse.ArgumentParser(description="Alberto v2 shared helpers-mcp stdio server")
    parser.add_argument(
        "--data-dir",
        default=os.environ.get("ALBERTO_DATA_DIR", "./data"),
    )
    args = parser.parse_args()
    server = build_helpers_mcp_server(Path(args.data_dir))
    server.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
