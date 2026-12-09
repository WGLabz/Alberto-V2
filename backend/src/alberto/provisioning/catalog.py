"""Built-in Marketplace Provider Preset Catalog & secret placeholder helpers (BKL-01)."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping

from alberto.models.domain.mcp import MCPServerConfig
from alberto.models.domain.presets import ProviderFieldSpec, ProviderPreset

_PLACEHOLDER_RE = re.compile(r"\$\{([A-Za-z0-9_]+)\}")

BUILTIN_PROVIDER_PRESETS: tuple[ProviderPreset, ...] = (
    ProviderPreset(
        provider_id="google_calendar",
        name="Google Calendar",
        description=(
            "Read events, check free/busy availability, and create or update calendar invites."
        ),
        icon="calendar",
        category="calendar",
        trust_zone="trusted_local",
        auth_method="oauth2_pkce",
        optional=False,
        default_display_label="Personal Calendar",
        default_transport="http",
        default_url="http://127.0.0.1:8102/mcp",
        default_headers={"Authorization": "Bearer ${OAUTH_ACCESS_TOKEN}"},
        config_fields=[
            ProviderFieldSpec(
                key="CALENDAR_ID",
                label="Default Calendar ID",
                placeholder="primary",
                required=False,
                help_text="Use 'primary' or a specific Google Calendar ID.",
            ),
        ],
        secret_fields=[
            ProviderFieldSpec(
                key="OAUTH_ACCESS_TOKEN",
                label="OAuth Access Token",
                placeholder="ya29....",
                required=False,
                secret=True,
                help_text="Stored encrypted in vault.db; populated by OAuth PKCE or manual token.",
            ),
            ProviderFieldSpec(
                key="OAUTH_REFRESH_TOKEN",
                label="OAuth Refresh Token",
                placeholder="1//...",
                required=False,
                secret=True,
            ),
        ],
        oauth_authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
        oauth_token_url="https://oauth2.googleapis.com/token",  # noqa: S106
        oauth_scopes=[
            "https://www.googleapis.com/auth/calendar.readonly",
            "https://www.googleapis.com/auth/calendar.events",
        ],
        setup_hint=(
            "Point to your Google Calendar MCP endpoint; add separate instances for Personal/Work."
        ),
    ),
    ProviderPreset(
        provider_id="gmail",
        name="Gmail",
        description=(
            "Triage inbox threads, search messages, and draft or send replies with HITL approval."
        ),
        icon="mail",
        category="communication",
        trust_zone="untrusted_input",
        auth_method="oauth2_pkce",
        optional=False,
        default_display_label="Personal Gmail",
        default_transport="http",
        default_url="http://127.0.0.1:8103/mcp",
        default_headers={"Authorization": "Bearer ${OAUTH_ACCESS_TOKEN}"},
        config_fields=[
            ProviderFieldSpec(
                key="ACCOUNT_EMAIL",
                label="Account Email",
                placeholder="you@gmail.com",
                required=False,
                help_text="Label helper for distinguishing Personal vs Work Gmail bots.",
            ),
        ],
        secret_fields=[
            ProviderFieldSpec(
                key="OAUTH_ACCESS_TOKEN",
                label="OAuth Access Token",
                placeholder="ya29....",
                required=False,
                secret=True,
                help_text="Stored encrypted in vault.db; never saved in registry.db.",
            ),
            ProviderFieldSpec(
                key="OAUTH_REFRESH_TOKEN",
                label="OAuth Refresh Token",
                placeholder="1//...",
                required=False,
                secret=True,
            ),
        ],
        oauth_authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
        oauth_token_url="https://oauth2.googleapis.com/token",  # noqa: S106
        oauth_scopes=[
            "https://www.googleapis.com/auth/gmail.readonly",
            "https://www.googleapis.com/auth/gmail.compose",
        ],
        setup_hint=(
            "Runs in untrusted_input zone (shell/host FS disabled); connect multiple accounts."
        ),
    ),
    ProviderPreset(
        provider_id="github",
        name="GitHub",
        description="Inspect repositories, issues, pull requests, and CI checks via GitHub MCP.",
        icon="git-branch",
        category="homelab",
        trust_zone="untrusted_input",
        auth_method="bearer",
        optional=False,
        default_display_label="GitHub",
        default_transport="http",
        default_url="https://api.githubcopilot.com/mcp/",
        default_headers={"Authorization": "Bearer ${GITHUB_PERSONAL_ACCESS_TOKEN}"},
        secret_fields=[
            ProviderFieldSpec(
                key="GITHUB_PERSONAL_ACCESS_TOKEN",
                label="Personal Access Token",
                placeholder="github_pat_...",
                required=True,
                secret=True,
                help_text="Fine-grained PAT scoped to repos; stored encrypted in vault.db.",
            ),
        ],
        setup_hint="Use a fine-grained GitHub PAT with minimal repo/issue permissions.",
    ),
    ProviderPreset(
        provider_id="notion",
        name="Notion",
        description="Search workspace pages, query databases, and draft structured Notion notes.",
        icon="book-open",
        category="research",
        trust_zone="untrusted_input",
        auth_method="bearer",
        optional=False,
        default_display_label="Notion Workspace",
        default_transport="http",
        default_url="https://mcp.notion.com/mcp",
        default_headers={"Authorization": "Bearer ${NOTION_API_KEY}"},
        secret_fields=[
            ProviderFieldSpec(
                key="NOTION_API_KEY",
                label="Notion Integration Token",
                placeholder="ntn_...",
                required=True,
                secret=True,
                help_text="Internal integration secret from notion.so/my-integrations.",
            ),
        ],
        setup_hint="Share specific Notion pages/databases with your internal integration token.",
    ),
    ProviderPreset(
        provider_id="caldav_imap",
        name="CalDAV / IMAP",
        description=(
            "Self-hosted or legacy email and calendar over TLS "
            "(Fastmail, Nextcloud, Radicale, Dovecot)."
        ),
        icon="server",
        category="communication",
        trust_zone="untrusted_input",
        auth_method="basic_tls",
        optional=False,
        default_display_label="Local Mail & Calendar",
        default_transport="http",
        default_url="http://127.0.0.1:8104/mcp",
        config_fields=[
            ProviderFieldSpec(
                key="CALDAV_URL",
                label="CalDAV URL",
                placeholder="https://cal.example.com/dav/",
                required=False,
            ),
            ProviderFieldSpec(
                key="IMAP_HOST",
                label="IMAP Host (TLS)",
                placeholder="imap.example.com:993",
                required=False,
            ),
            ProviderFieldSpec(
                key="USERNAME",
                label="Username",
                placeholder="user@example.com",
                required=True,
            ),
        ],
        secret_fields=[
            ProviderFieldSpec(
                key="PASSWORD",
                label="App Password",
                placeholder="app-specific-password",
                required=True,
                secret=True,
                help_text="Encrypted in vault.db; use TLS + app-specific password.",
            ),
        ],
        setup_hint=(
            "Use TLS endpoints and app-specific passwords; credentials are encrypted in vault.db."
        ),
    ),
    ProviderPreset(
        provider_id="home_assistant",
        name="Home Assistant",
        description=(
            "Optional smart-home specialist for lights, climate, sensors, scenes, and automations."
        ),
        icon="home",
        category="smart_home",
        trust_zone="trusted_local",
        auth_method="bearer",
        optional=True,
        default_display_label="Home Assistant",
        default_transport="http",
        default_url="http://homeassistant.local:8123/mcp_server/sse",
        default_headers={"Authorization": "Bearer ${HA_LONG_LIVED_TOKEN}"},
        secret_fields=[
            ProviderFieldSpec(
                key="HA_LONG_LIVED_TOKEN",
                label="Long-Lived Access Token",
                placeholder="eyJhbGciOi...",
                required=True,
                secret=True,
                help_text="Home Assistant Profile -> Security -> Long-Lived Access Tokens.",
            ),
        ],
        setup_hint=(
            "Enable the built-in MCP Server integration in Home Assistant or point to ha-mcp."
        ),
    ),
    ProviderPreset(
        provider_id="custom_mcp",
        name="Custom MCP Server",
        description=(
            "Connect any Streamable HTTP or local stdio MCP server as a dedicated specialist bot."
        ),
        icon="plug",
        category="utility",
        trust_zone="trusted_local",
        auth_method="none",
        optional=False,
        default_display_label="Custom MCP",
        default_transport="http",
        default_url="http://127.0.0.1:8101/mcp",
        setup_hint="Provide any MCP Streamable HTTP endpoint or local stdio command.",
    ),
)

_PRESETS_BY_ID: dict[str, ProviderPreset] = {
    preset.provider_id: preset for preset in BUILTIN_PROVIDER_PRESETS
}


def list_provider_presets() -> list[ProviderPreset]:
    """Return all built-in Marketplace provider presets in display order."""
    return list(BUILTIN_PROVIDER_PRESETS)


def get_provider_preset(provider_id: str) -> ProviderPreset | None:
    """Lookup a built-in provider preset by provider_id, or None for unknown/custom IDs."""
    return _PRESETS_BY_ID.get(provider_id)


def catalog_etag() -> str:
    """Compute a stable weak/strong ETag over the serialized built-in preset catalog."""
    payload = json.dumps(
        [p.model_dump(mode="json") for p in BUILTIN_PROVIDER_PRESETS],
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()[:16]
    return f'"{digest}"'


def build_preset_server_config(
    preset: ProviderPreset,
    *,
    url_override: str | None = None,
    config_values: Mapping[str, str] | None = None,
) -> MCPServerConfig:
    """Build a sanitized MCPServerConfig from a preset (placeholders intact, zero raw secrets)."""
    env = dict(preset.default_env)
    if config_values:
        allowed_keys = {f.key for f in preset.config_fields}
        for key, value in config_values.items():
            if value and (not allowed_keys or key in allowed_keys):
                env[key] = value

    if preset.default_transport == "stdio":
        return MCPServerConfig(
            server_id=preset.provider_id,
            transport="stdio",
            command=preset.default_command,
            args=list(preset.default_args),
            env=env,
        )

    url = (url_override or preset.default_url or "").strip()
    return MCPServerConfig(
        server_id=preset.provider_id,
        transport="http",
        url=url,
        headers=dict(preset.default_headers),
        env=env,
    )


def resolve_secret_placeholders(
    server_cfg: MCPServerConfig,
    secrets: Mapping[str, str] | None,
) -> MCPServerConfig:
    """Return a copy of server_cfg with vault secrets merged into env & ${KEY} headers resolved."""
    if not secrets:
        return server_cfg

    def _subst(template: str) -> str:
        return _PLACEHOLDER_RE.sub(
            lambda m: secrets.get(m.group(1), m.group(0)),
            template,
        )

    resolved_headers = {k: _subst(v) for k, v in server_cfg.headers.items()}
    resolved_env = {**server_cfg.env, **secrets}
    resolved_url = _subst(server_cfg.url) if server_cfg.url else None
    return server_cfg.model_copy(
        update={
            "url": resolved_url,
            "headers": resolved_headers,
            "env": resolved_env,
        }
    )
