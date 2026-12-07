"""SSRF-guarded stdio MCP 2.3 http-tool-proxy server for OpenAPI integrations (P1-02)."""

from __future__ import annotations

import argparse
import json
import os
from typing import Any

from mcp.server.mcpserver import MCPServer

from alberto.provisioning.openapi import SSRFGuardedHttpToolProxy


def build_proxy_server(
    *,
    base_url: str,
    auth_header_name: str = "Authorization",
    auth_header_value: str = "",
) -> MCPServer:
    headers = {auth_header_name: auth_header_value} if auth_header_value else {}
    proxy = SSRFGuardedHttpToolProxy(base_url=base_url, auth_headers=headers)
    server = MCPServer("http-tool-proxy")

    @server.tool()
    async def http_request(
        method: str,
        path: str,
        params_json: str = "{}",
        body_json: str = "",
    ) -> str:
        """Execute an SSRF-guarded HTTP request with out-of-band auth injection."""
        params: dict[str, Any] = json.loads(params_json) if params_json else {}
        body: dict[str, Any] | None = json.loads(body_json) if body_json else None
        result = await proxy.invoke(method=method, path=path, params=params, json_body=body)
        return json.dumps(result)

    return server


def main() -> int:
    parser = argparse.ArgumentParser(description="Alberto v2 SSRF-guarded http-tool-proxy MCP")
    parser.add_argument("--base-url", default=os.environ.get("HTTP_PROXY_BASE_URL", ""))
    args = parser.parse_args()
    server = build_proxy_server(
        base_url=args.base_url,
        auth_header_value=os.environ.get("HTTP_PROXY_AUTH_HEADER", ""),
    )
    server.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
