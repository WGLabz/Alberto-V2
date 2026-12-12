"""OAuth 2.1 PKCE manager with multi-instance vault isolation & refresh rotation (P1-01)."""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import httpx

from alberto.core.vault import CredentialVault


class OAuthStateError(PermissionError):
    """Raised on invalid, expired, or replayed OAuth 2.1 state parameter."""


@dataclass(frozen=True)
class OAuthProviderEndpoints:
    provider_id: str
    authorize_url: str
    token_url: str
    client_id: str
    scopes: tuple[str, ...]
    client_secret: str = ""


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
        query = urlencode(
            {
                "response_type": "code",
                "client_id": provider.client_id,
                "redirect_uri": redirect_uri,
                "scope": " ".join(provider.scopes),
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "access_type": "offline",
                "prompt": "consent",
            }
        )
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
