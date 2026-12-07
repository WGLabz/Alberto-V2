"""Shared helpers-mcp stdio server exposing Deno JS helpers to Butler & Bots (P4-01)."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from alberto.agents.helpers import JSHelperRunner
from alberto.core.config import Settings
from alberto.stores.registry import get_helper, list_helpers


def build_helpers_mcp_server(
    data_dir: Path,
    *,
    runner: JSHelperRunner | None = None,
) -> MCPServer:
    """Create an MCPServer exposing list_helpers and run_helper over registry.db."""
    cfg = Settings(data_dir=data_dir)
    js_runner = runner or JSHelperRunner()
    server = MCPServer("helpers-mcp")

    @server.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False))
    async def list_helpers_tool() -> str:
        """List available deterministic JS helpers (id, name, summary, input_schema)."""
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
