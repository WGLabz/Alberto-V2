"""OAuth 2.1 PKCE manager with multi-instance vault isolation & refresh rotation (P1-01)."""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx

from alberto.core.vault import CredentialVault


class OAuthStateError(PermissionError):
    """Raised on invalid, expired, or replayed OAuth 2.1 state parameter."""


class OAuthDiscoveryError(RuntimeError):
    """Raised when MCP OAuth 2.1 metadata discovery or dynamic registration fails."""


@dataclass(frozen=True)
class OAuthProviderEndpoints:
    provider_id: str
    authorize_url: str
    token_url: str
    client_id: str
    scopes: tuple[str, ...]
    client_secret: str = ""
    include_offline_prompt: bool = True


async def _fetch_json_ok(cli: httpx.AsyncClient, url: str) -> dict[str, Any] | None:
    try:
        resp = await cli.get(url, headers={"Accept": "application/json"})
    except httpx.HTTPError:
        return None
    if resp.status_code != 200:
        return None
    try:
        data = resp.json()
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


async def discover_mcp_oauth_endpoints(
    *,
    mcp_url: str,
    provider_id: str,
    redirect_uri: str,
    client_id: str | None = None,
    client_secret: str | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> OAuthProviderEndpoints:
    """Discover MCP OAuth 2.1 endpoints (RFC 9728 + RFC 8414) and run RFC 7591 DCR if needed."""
    parsed = urlsplit(mcp_url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise OAuthDiscoveryError(f"Invalid MCP URL for OAuth discovery: '{mcp_url}'")

    origin = f"{parsed.scheme}://{parsed.netloc}"
    path = parsed.path.rstrip("/")

    async def _run(cli: httpx.AsyncClient) -> OAuthProviderEndpoints:
        # 1. Protected Resource Metadata (RFC 9728)
        prm_candidates = [f"{origin}/.well-known/oauth-protected-resource"]
        if path:
            prm_candidates.insert(0, f"{origin}/.well-known/oauth-protected-resource{path}")

        auth_server_base = origin
        prm_scopes: list[str] = []
        for candidate in prm_candidates:
            prm = await _fetch_json_ok(cli, candidate)
            if not prm:
                continue
            servers = prm.get("authorization_servers")
            if isinstance(servers, list) and servers and isinstance(servers[0], str):
                auth_server_base = servers[0].rstrip("/")
            if isinstance(prm.get("scopes_supported"), list):
                prm_scopes = [str(s) for s in prm["scopes_supported"] if isinstance(s, str)]
            break

        # 2. Authorization Server Metadata (RFC 8414 / OIDC fallback)
        as_parsed = urlsplit(auth_server_base)
        as_origin = f"{as_parsed.scheme}://{as_parsed.netloc}"
        as_path = as_parsed.path.rstrip("/")
        as_candidates = [
            f"{auth_server_base}/.well-known/oauth-authorization-server",
            f"{auth_server_base}/.well-known/openid-configuration",
        ]
        if as_path:
            as_candidates.insert(
                0, f"{as_origin}/.well-known/oauth-authorization-server{as_path}"
            )
        if auth_server_base != origin:
            as_candidates.append(f"{origin}/.well-known/oauth-authorization-server")

        as_meta: dict[str, Any] | None = None
        for candidate in as_candidates:
            as_meta = await _fetch_json_ok(cli, candidate)
            if as_meta and as_meta.get("authorization_endpoint") and as_meta.get("token_endpoint"):
                break
            as_meta = None

        if as_meta is None:
            raise OAuthDiscoveryError(
                f"Could not discover OAuth 2.1 metadata from '{origin}'. "
                "Verify the server is running in OAuth mode (e.g. ha-mcp-oauth) and reachable."
            )

        authorize_url = str(as_meta["authorization_endpoint"])
        token_url = str(as_meta["token_endpoint"])
        registration_url = str(as_meta.get("registration_endpoint") or "").strip()

        resolved_cid = (client_id or "").strip()
        resolved_csec = (client_secret or "").strip()

        # 3. Dynamic Client Registration (RFC 7591) when no static client_id is provided
        if not resolved_cid:
            if not registration_url:
                raise OAuthDiscoveryError(
                    "OAuth server does not advertise a registration_endpoint; "
                    "provide a Client ID manually."
                )
            reg_payload = {
                "client_name": "Alberto",
                "redirect_uris": [redirect_uri],
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
            }
            try:
                reg_resp = await cli.post(registration_url, json=reg_payload)
                reg_resp.raise_for_status()
                reg_data = reg_resp.json()
            except Exception as exc:
                raise OAuthDiscoveryError(
                    f"Dynamic Client Registration failed at '{registration_url}': {exc}"
                ) from exc
            resolved_cid = str(reg_data.get("client_id") or "").strip()
            if not resolved_csec and reg_data.get("client_secret"):
                resolved_csec = str(reg_data["client_secret"]).strip()
            if not resolved_cid:
                raise OAuthDiscoveryError("Dynamic Client Registration did not return a client_id.")

        return OAuthProviderEndpoints(
            provider_id=provider_id,
            authorize_url=authorize_url,
            token_url=token_url,
            client_id=resolved_cid,
            scopes=tuple(prm_scopes),
            client_secret=resolved_csec,
            include_offline_prompt=False,
        )

    if http_client is not None:
        return await _run(http_client)
    async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as cli:
        return await _run(cli)


@dataclass(frozen=True)
class PendingPKCEState:
    state: str
    code_verifier: str
    integration_instance_id: str
    redirect_uri: str
    expires_monotonic: float
    provider: OAuthProviderEndpoints | None = None


class OAuth2PKCEService:
    """Manages OAuth 2.1 PKCE flows with strict per-integration-instance vault isolation."""

    def __init__(
        self,
        vault: CredentialVault,
        *,
        http_client: httpx.AsyncClient | None = None,
        state_ttl_sec: float = 600.0,
    ) -> None:
        self._vault = vault
        self._http = http_client
        self._state_ttl_sec = state_ttl_sec
        self._pending: dict[str, PendingPKCEState] = {}

    @staticmethod
    def compute_s256_challenge(code_verifier: str) -> str:
        digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
        return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")

    def start_authorization(
        self,
        *,
        provider: OAuthProviderEndpoints,
        integration_instance_id: str,
        redirect_uri: str,
    ) -> tuple[str, str]:
        """Create PKCE verifier/state and return (authorization_url, state)."""
        state = secrets.token_urlsafe(24)
        verifier = secrets.token_urlsafe(48)
        challenge = self.compute_s256_challenge(verifier)
        self._pending[state] = PendingPKCEState(
            state=state,
            code_verifier=verifier,
            integration_instance_id=integration_instance_id,
            redirect_uri=redirect_uri,
            expires_monotonic=time.monotonic() + self._state_ttl_sec,
            provider=provider,
        )
        params: dict[str, str] = {
            "response_type": "code",
            "client_id": provider.client_id,
            "redirect_uri": redirect_uri,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        if provider.scopes:
            params["scope"] = " ".join(provider.scopes)
        if provider.include_offline_prompt:
            params["access_type"] = "offline"
            params["prompt"] = "consent"
        query = urlencode(params)
        return f"{provider.authorize_url}?{query}", state

    async def exchange_code(
        self,
        *,
        provider: OAuthProviderEndpoints | None = None,
        state: str,
        code: str,
    ) -> dict[str, Any]:
        """Consume single-use PKCE state, exchange code for tokens, and persist in vault.db."""
        pending = self._pending.pop(state, None)
        if pending is None or time.monotonic() > pending.expires_monotonic:
            raise OAuthStateError("OAuth state is invalid, expired, or already used")
        resolved_provider = provider or pending.provider
        if resolved_provider is None:
            raise OAuthStateError("OAuth provider endpoints missing for state")

        form = {
            "grant_type": "authorization_code",
            "client_id": resolved_provider.client_id,
            "code": code,
            "redirect_uri": pending.redirect_uri,
            "code_verifier": pending.code_verifier,
        }
        if resolved_provider.client_secret:
            form["client_secret"] = resolved_provider.client_secret
        token_data = await self._post_token(resolved_provider.token_url, form)
        await self._store_tokens(pending.integration_instance_id, token_data)
        await self._vault.put_secret(
            "integration_instance",
            pending.integration_instance_id,
            "OAUTH_TOKEN_URL",
            resolved_provider.token_url,
        )
        await self._vault.put_secret(
            "integration_instance",
            pending.integration_instance_id,
            "OAUTH_CLIENT_ID",
            resolved_provider.client_id,
        )
        if resolved_provider.client_secret:
            await self._vault.put_secret(
                "integration_instance",
                pending.integration_instance_id,
                "OAUTH_CLIENT_SECRET",
                resolved_provider.client_secret,
            )
        return {
            "integration_instance_id": pending.integration_instance_id,
            "provider_id": resolved_provider.provider_id,
            "scope": token_data.get("scope", ""),
            "expires_in": int(token_data.get("expires_in", 3600)),
        }

    async def rotate_refresh_token(
        self,
        *,
        provider: OAuthProviderEndpoints,
        integration_instance_id: str,
    ) -> str:
        """Use stored OAUTH_REFRESH_TOKEN to mint and persist rotated tokens in vault.db."""
        refresh_tok = await self._vault.get_secret(
            "integration_instance", integration_instance_id, "OAUTH_REFRESH_TOKEN"
        )
        if not refresh_tok:
            raise OAuthStateError(f"No refresh token stored for '{integration_instance_id}'")
        form = {
            "grant_type": "refresh_token",
            "client_id": provider.client_id,
            "refresh_token": refresh_tok,
        }
        if provider.client_secret:
            form["client_secret"] = provider.client_secret
        token_data = await self._post_token(provider.token_url, form)
        await self._store_tokens(integration_instance_id, token_data)
        return str(token_data["access_token"])

    async def _post_token(self, token_url: str, form: dict[str, str]) -> dict[str, Any]:
        if self._http is not None:
            resp = await self._http.post(token_url, data=form)
        else:
            async with httpx.AsyncClient(timeout=15.0) as cli:
                resp = await cli.post(token_url, data=form)
        resp.raise_for_status()
        return dict(resp.json())

    async def _store_tokens(self, integration_instance_id: str, token_data: dict[str, Any]) -> None:
        expires_in = int(token_data.get("expires_in", 3600))
        exp_iso = (datetime.now(UTC) + timedelta(seconds=expires_in)).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ"
        )
        await self._vault.put_secret(
            "integration_instance",
            integration_instance_id,
            "OAUTH_ACCESS_TOKEN",
            str(token_data["access_token"]),
            expires_at=exp_iso,
        )
        if token_data.get("refresh_token"):
            await self._vault.put_secret(
                "integration_instance",
                integration_instance_id,
                "OAUTH_REFRESH_TOKEN",
                str(token_data["refresh_token"]),
            )
