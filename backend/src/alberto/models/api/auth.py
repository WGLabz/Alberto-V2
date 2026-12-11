"""Pydantic v2 DTOs for shared /api/v1/auth and /api/v1/users endpoints."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ClientPlatform = Literal["web", "ios", "android", "cli"]
UserRole = Literal["owner", "adult", "child"]


class UserInfo(BaseModel):
    id: str
    username: str
    display_name: str
    role: UserRole
    is_active: bool = True
    created_at: str = ""
    updated_at: str = ""


class UserCreateRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    display_name: str = Field(..., min_length=1, max_length=80)
    password: str = Field(..., min_length=4, max_length=256)
    role: Literal["adult", "child"] = "adult"


class UserUpdateRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    password: str | None = Field(default=None, min_length=4, max_length=256)
    role: Literal["adult", "child"] | None = None
    is_active: bool | None = None


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1)
    password: str = Field(..., min_length=1)
    device_name: str = Field(default="Web Console", min_length=1, max_length=120)
    platform: ClientPlatform = "web"


class RefreshRequest(BaseModel):
    refresh_token: str = Field(..., min_length=16)


class ClientSessionInfo(BaseModel):
    id: str
    user_id: str = "usr_primary"
    user: UserInfo | None = None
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


class QrPairCreateRequest(BaseModel):
    target_user_id: str | None = None


class QrPairCreateResponse(BaseModel):
    pair_code: str
    base_url: str
    target_user_id: str = "usr_primary"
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
