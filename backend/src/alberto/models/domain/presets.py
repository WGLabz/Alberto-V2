"""Pydantic v2 domain models for built-in Marketplace provider presets (BKL-01)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from alberto.models.domain.mcp import MCPTransportType
from alberto.models.llm.provisioning import AgentCategory

ProviderAuthMethod = Literal["oauth2_pkce", "api_key", "bearer", "basic_tls", "none"]
TrustZone = Literal["trusted_local", "untrusted_input", "remote_untrusted"]


class ProviderFieldSpec(BaseModel):
    """Describes a user-supplied configuration or secret field for a provider preset."""

    key: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=80)
    placeholder: str = ""
    required: bool = True
    secret: bool = False
    help_text: str = ""


class ProviderPreset(BaseModel):
    """Static turnkey template for onboarding a specialist integration in Marketplace."""

    provider_id: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=80)
    description: str = Field(..., min_length=1, max_length=240)
    icon: str = Field(default="plug", max_length=40)
    category: AgentCategory = "utility"
    trust_zone: TrustZone = "trusted_local"
    auth_method: ProviderAuthMethod = "none"
    optional: bool = False
    multi_instance: bool = True
    default_display_label: str = Field(..., min_length=1, max_length=80)
    default_transport: MCPTransportType = "http"
    default_url: str | None = None
    default_command: str | None = None
    default_args: list[str] = Field(default_factory=list)
    default_headers: dict[str, str] = Field(default_factory=dict)
    default_env: dict[str, str] = Field(default_factory=dict)
    config_fields: list[ProviderFieldSpec] = Field(default_factory=list)
    secret_fields: list[ProviderFieldSpec] = Field(default_factory=list)
    oauth_authorize_url: str | None = None
    oauth_token_url: str | None = None
    oauth_scopes: list[str] = Field(default_factory=list)
    setup_hint: str = ""
