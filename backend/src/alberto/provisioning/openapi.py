"""OpenAPI 3.x discovery & SSRF-guarded HTTP tool executor (P1-02)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

import httpx

from alberto.core.ssrf import validate_outbound_url

HttpPermissionClass = Literal["read", "write", "destructive"]


@dataclass(frozen=True)
class OpenAPIToolDef:
    tool_name: str
    method: str
    path: str
    description: str
    permission_class: HttpPermissionClass
    quarantined_by_default: bool
    requires_approval_by_default: bool
    input_schema: dict[str, Any]


def classify_http_method(method: str) -> tuple[HttpPermissionClass, bool, bool]:
    """Return (permission_class, quarantined_by_default, requires_approval_by_default)."""
    m = method.upper()
    if m in ("GET", "HEAD"):
        return "read", False, False
    if m == "DELETE":
        return "destructive", True, True
    return "write", True, True


def parse_openapi_spec(spec: dict[str, Any]) -> list[OpenAPIToolDef]:
    """Parse OpenAPI 3.x paths into classified, quarantined-by-default tool definitions."""
    paths = spec.get("paths")
    if not isinstance(paths, dict):
        return []
    tools: list[OpenAPIToolDef] = []
    for path, path_item in paths.items():
        if not isinstance(path_item, dict):
            continue
        for method in ("get", "post", "put", "patch", "delete"):
            op = path_item.get(method)
            if not isinstance(op, dict):
                continue
            raw_id = str(op.get("operationId") or f"{method}_{path}")
            tool_name = re.sub(r"[^a-zA-Z0-9_]+", "_", raw_id).strip("_").lower()
            desc = str(op.get("summary") or op.get("description") or f"{method.upper()} {path}")
            perm_class, quarantined, req_approval = classify_http_method(method)

            props: dict[str, Any] = {}
            required: list[str] = []
            for param in op.get("parameters") or []:
                if isinstance(param, dict) and "name" in param:
                    pname = str(param["name"])
                    raw_schema = param.get("schema")
                    schema: dict[str, Any] = raw_schema if isinstance(raw_schema, dict) else {}
                    props[pname] = {
                        "type": str(schema.get("type", "string")),
                        "description": str(param.get("description") or ""),
                    }
                    if param.get("required"):
                        required.append(pname)

            tools.append(
                OpenAPIToolDef(
                    tool_name=tool_name,
                    method=method.upper(),
                    path=str(path),
                    description=desc,
                    permission_class=perm_class,
                    quarantined_by_default=quarantined,
                    requires_approval_by_default=req_approval,
                    input_schema={"type": "object", "properties": props, "required": required},
                )
            )
    tools.sort(key=lambda t: t.tool_name)
    return tools


class SSRFGuardedHttpToolProxy:
    """Executes OpenAPI HTTP tools with out-of-band auth injection and mandatory SSRF checks."""

    def __init__(
        self,
        *,
        base_url: str,
        auth_headers: dict[str, str] | None = None,
        http_client: httpx.AsyncClient | None = None,
        resolve_dns: bool = True,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._auth_headers = dict(auth_headers or {})
        self._http = http_client
        self._resolve_dns = resolve_dns

    async def invoke(
        self,
        *,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        full_url = f"{self._base_url}/{path.lstrip('/')}"
        validate_outbound_url(full_url, resolve_dns=self._resolve_dns)

        if self._http is not None:
            resp = await self._http.request(
                method.upper(),
                full_url,
                params=params,
                json=json_body,
                headers=self._auth_headers,
            )
        else:
            async with httpx.AsyncClient(timeout=30.0, follow_redirects=False) as cli:
                resp = await cli.request(
                    method.upper(),
                    full_url,
                    params=params,
                    json=json_body,
                    headers=self._auth_headers,
                )
        return {
            "status_code": resp.status_code,
            "body": resp.text[:8192],
        }
