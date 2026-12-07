"""Pydantic v2 DTOs for shared /api/v1/auth endpoints (Web Console & Flutter Mobile)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ClientPlatform = Literal["web", "ios", "android", "cli"]


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1)
    password: str = Field(..., min_length=1)
    device_name: str = Field(default="Web Console", min_length=1, max_length=120)
    platform: ClientPlatform = "web"


class RefreshRequest(BaseModel):
    refresh_token: str = Field(..., min_length=16)


class ClientSessionInfo(BaseModel):
    id: str
    device_name: str
    platform: ClientPlatform
    last_seen_at: str
    expires_at: str
    created_at: str
    revoked_at: str | None = None


class AuthTokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["Bearer"] = "Bearer"  # noqa: S105
    expires_in_sec: int
    session: ClientSessionInfo


class QrPairCreateResponse(BaseModel):
    pair_code: str
    base_url: str
    expires_at: str
    ttl_sec: int


class QrPairClaimRequest(BaseModel):
    pair_code: str = Field(..., min_length=16)
    device_name: str = Field(default="Flutter Mobile", min_length=1, max_length=120)
    platform: ClientPlatform = "ios"


class WsTicketResponse(BaseModel):
    ticket: str
    expires_at: str
    ttl_sec: int
