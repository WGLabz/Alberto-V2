"""OAuth 2.1 PKCE start & callback routes for Marketplace integrations (/api/v1/oauth/*)."""

from __future__ import annotations

import html
import os
from contextlib import suppress
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from alberto.api.v1.auth import make_require_adult
from alberto.core.config import Settings
from alberto.core.vault import CredentialVault
from alberto.hub.auth import AuthService
from alberto.provisioning.catalog import get_provider_preset
from alberto.provisioning.oauth import (
    OAuth2PKCEService,
    OAuthDiscoveryError,
    OAuthProviderEndpoints,
    OAuthStateError,
    discover_mcp_oauth_endpoints,
)


class OAuthStartRequest(BaseModel):
    provider_id: str = Field(..., min_length=1)
    integration_instance_id: str = Field(..., min_length=1)
    mcp_url: str | None = None
    client_id: str | None = None
    client_secret: str | None = None
    redirect_uri: str | None = None


def create_oauth_router(
    *,
    settings: Settings,
    auth: AuthService,
    vault: CredentialVault,
    oauth_service: OAuth2PKCEService | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1/oauth", tags=["oauth"])
    require_auth = make_require_adult(auth)
    svc = oauth_service or OAuth2PKCEService(vault)

    @router.post("/start")
    async def oauth_start(
        body: OAuthStartRequest,
        _: dict[str, Any] = Depends(require_auth),  # noqa: B008
    ) -> dict[str, Any]:
        preset = get_provider_preset(body.provider_id)
        redirect_uri = (body.redirect_uri or settings.public_callback_url).strip()

        if preset is not None and preset.oauth_authorize_url and preset.oauth_token_url:
            stored_client_id = (
                await vault.get_secret(
                    "integration_instance", body.integration_instance_id, "OAUTH_CLIENT_ID"
                )
                or ""
            ).strip()
            stored_client_secret = (
                await vault.get_secret(
                    "integration_instance", body.integration_instance_id, "OAUTH_CLIENT_SECRET"
                )
                or ""
            ).strip()
            client_id = (
                (body.client_id or "").strip()
                or stored_client_id
                or os.environ.get("ALBERTO_GOOGLE_OAUTH_CLIENT_ID", "").strip()
            )
            client_secret = (
                (body.client_secret or "").strip()
                or stored_client_secret
                or os.environ.get("ALBERTO_GOOGLE_OAUTH_CLIENT_SECRET", "").strip()
            )
            if not client_id:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "Missing Google OAuth Client ID. Enter it in the Marketplace form or set "
                        "ALBERTO_GOOGLE_OAUTH_CLIENT_ID in .env."
                    ),
                )
            endpoints = OAuthProviderEndpoints(
                provider_id=preset.provider_id,
                authorize_url=preset.oauth_authorize_url,
                token_url=preset.oauth_token_url,
                client_id=client_id,
                scopes=tuple(preset.oauth_scopes),
                client_secret=client_secret,
            )
        elif (body.mcp_url or "").strip():
            try:
                endpoints = await discover_mcp_oauth_endpoints(
                    mcp_url=str(body.mcp_url).strip(),
                    provider_id=body.provider_id,
                    redirect_uri=redirect_uri,
                    client_id=(body.client_id or "").strip() or None,
                    client_secret=(body.client_secret or "").strip() or None,
                    http_client=svc._http,  # noqa: SLF001
                )
            except OAuthDiscoveryError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        else:
            if preset is None:
                raise HTTPException(
                    status_code=404, detail=f"Unknown provider '{body.provider_id}'"
                )
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Provider '{body.provider_id}' requires 'mcp_url' for MCP OAuth 2.1 discovery"
                ),
            )

        if endpoints.client_secret:
            await vault.put_secret(
                "integration_instance",
                body.integration_instance_id,
                "OAUTH_CLIENT_SECRET",
                endpoints.client_secret,
            )

        authorization_url, state = svc.start_authorization(
            provider=endpoints,
            integration_instance_id=body.integration_instance_id,
            redirect_uri=redirect_uri,
        )
        return {
            "authorization_url": authorization_url,
            "state": state,
            "redirect_uri": redirect_uri,
        }

    @router.get("/callback", response_class=HTMLResponse)
    async def oauth_callback(
        code: str | None = Query(default=None),
        state: str | None = Query(default=None),
        error: str | None = Query(default=None),
    ) -> HTMLResponse:
        if error:
            safe_err = html.escape(error)
            return HTMLResponse(
                content=_callback_html(ok=False, message=f"Authorization denied: {safe_err}"),
                status_code=400,
            )
        if not code or not state:
            return HTMLResponse(
                content=_callback_html(ok=False, message="Missing authorization code or state."),
                status_code=400,
            )
        try:
            result = await svc.exchange_code(state=state, code=code)
        except OAuthStateError as exc:
            return HTMLResponse(
                content=_callback_html(ok=False, message=html.escape(str(exc))),
                status_code=400,
            )
        except Exception as exc:
            return HTMLResponse(
                content=_callback_html(
                    ok=False, message=f"Token exchange failed: {html.escape(str(exc))}"
                ),
                status_code=502,
            )

        inst_id = str(result.get("integration_instance_id", ""))
        if inst_id:
            with suppress(Exception):
                from alberto.stores.harvest import reset_auth_required_recipes

                await reset_auth_required_recipes(
                    settings.control_db_path("automation"),
                    settings.control_db_path("registry"),
                    integration_instance_id=inst_id,
                )

        return HTMLResponse(
            content=_callback_html(
                ok=True,
                message=(
                    "Connected! Tokens saved securely in Alberto Vault. You can close this tab."
                ),
                instance_id=inst_id,
                provider_id=str(result.get("provider_id", "")),
            )
        )

    return router


def _callback_html(*, ok: bool, message: str, instance_id: str = "", provider_id: str = "") -> str:
    payload_ok = "true" if ok else "false"
    safe_inst = html.escape(instance_id)
    safe_prov = html.escape(provider_id)
    title = "Alberto — Connected" if ok else "Alberto — Authorization Failed"
    accent = "#5FA878" if ok else "#E06C65"
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>{title}</title>
  <style>
    body {{
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
      background: #141210; color: #F2EDE7;
      display: flex; align-items: center; justify-content: center;
      min-height: 100vh; margin: 0;
    }}
    .card {{
      background: #1B1917; border: 1px solid rgba(255,245,235,0.1);
      border-radius: 10px; padding: 24px 28px; max-width: 420px; text-align: center;
    }}
    h2 {{ margin: 0 0 8px; font-size: 18px; color: {accent}; }}
    p {{ margin: 0; font-size: 14px; color: #9E968E; line-height: 1.5; }}
  </style>
</head>
<body>
  <div class="card">
    <h2>{title}</h2>
    <p>{message}</p>
  </div>
  <script>
    try {{
      if (window.opener) {{
        window.opener.postMessage({{
          type: 'alberto_oauth_complete',
          ok: {payload_ok},
          integration_instance_id: '{safe_inst}',
          provider_id: '{safe_prov}'
        }}, '*');
      }}
      if ({payload_ok}) setTimeout(() => window.close(), 1200);
    }} catch (e) {{}}
  </script>
</body>
</html>"""
