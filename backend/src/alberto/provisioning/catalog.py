"""Built-in Marketplace Provider Preset Catalog & secret placeholder helpers (BKL-01)."""

from __future__ import annotations

import hashlib
import json
import re
import sys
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
        default_url="https://calendarmcp.googleapis.com/mcp/v1",
        default_headers={"Authorization": "Bearer ${OAUTH_ACCESS_TOKEN}"},
        config_fields=[
            ProviderFieldSpec(
                key="OAUTH_CLIENT_ID",
                label="Google OAuth Client ID",
                placeholder="1234567890-abc.apps.googleusercontent.com",
                required=False,
                help_text="From Google Cloud Console (Web App OAuth Client; redirect URI: http://localhost:8000/api/v1/oauth/callback).",
            ),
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
                key="OAUTH_CLIENT_SECRET",
                label="Google OAuth Client Secret",
                placeholder="GOCSPX-...",
                required=False,
                secret=True,
                help_text=(
                    "Stored encrypted in vault.db; required for Google Web OAuth token exchange."
                ),
            ),
            ProviderFieldSpec(
                key="OAUTH_ACCESS_TOKEN",
                label="OAuth Access Token",
                placeholder="ya29....",
                required=False,
                secret=True,
                help_text="Populated automatically by Sign in with Google (or paste manually).",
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
            "Uses Google's official free remote Calendar MCP (calendarmcp.googleapis.com/mcp/v1). "
            "Enable Google Calendar API in Google Cloud Console "
            "and add separate instances for Personal/Work."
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
        default_url="https://gmailmcp.googleapis.com/mcp/v1",
        default_headers={"Authorization": "Bearer ${OAUTH_ACCESS_TOKEN}"},
        config_fields=[
            ProviderFieldSpec(
                key="OAUTH_CLIENT_ID",
                label="Google OAuth Client ID",
                placeholder="1234567890-abc.apps.googleusercontent.com",
                required=False,
                help_text="Leave blank if ALBERTO_GOOGLE_OAUTH_CLIENT_ID is set in .env.",
            ),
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
                key="OAUTH_CLIENT_SECRET",
                label="Google OAuth Client Secret",
                placeholder="GOCSPX-...",
                required=False,
                secret=True,
                help_text="Leave blank if ALBERTO_GOOGLE_OAUTH_CLIENT_SECRET is set in .env.",
            ),
            ProviderFieldSpec(
                key="OAUTH_ACCESS_TOKEN",
                label="OAuth Access Token",
                placeholder="ya29....",
                required=False,
                secret=True,
                help_text="Populated automatically by Sign in with Google (or paste manually).",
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
            "Uses Google's official remote Gmail MCP (gmailmcp.googleapis.com/mcp/v1). "
            "Enable Gmail MCP in Google Cloud Console; runs in untrusted_input zone."
        ),
    ),
    ProviderPreset(
        provider_id="google_drive",
        name="Google Drive",
        description=(
            "Search, read, and organize files and folders in Google Drive via official Drive MCP."
        ),
        icon="folder",
        category="utility",
        trust_zone="trusted_local",
        auth_method="oauth2_pkce",
        optional=True,
        default_display_label="Personal Drive",
        default_transport="http",
        default_url="https://drivemcp.googleapis.com/mcp/v1",
        default_headers={"Authorization": "Bearer ${OAUTH_ACCESS_TOKEN}"},
        config_fields=[
            ProviderFieldSpec(
                key="OAUTH_CLIENT_ID",
                label="Google OAuth Client ID",
                placeholder="1234567890-abc.apps.googleusercontent.com",
                required=False,
                help_text="Leave blank if ALBERTO_GOOGLE_OAUTH_CLIENT_ID is set in .env.",
            ),
        ],
        secret_fields=[
            ProviderFieldSpec(
                key="OAUTH_CLIENT_SECRET",
                label="Google OAuth Client Secret",
                placeholder="GOCSPX-...",
                required=False,
                secret=True,
                help_text="Leave blank if ALBERTO_GOOGLE_OAUTH_CLIENT_SECRET is set in .env.",
            ),
            ProviderFieldSpec(
                key="OAUTH_ACCESS_TOKEN",
                label="OAuth Access Token",
                placeholder="ya29....",
                required=False,
                secret=True,
                help_text="Populated automatically by Sign in with Google (or paste manually).",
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
            "https://www.googleapis.com/auth/drive.readonly",
            "https://www.googleapis.com/auth/drive.file",
        ],
        setup_hint=(
            "Uses Google's official remote Google Drive MCP (drivemcp.googleapis.com/mcp/v1). "
            "Enable Google Drive MCP in Google Cloud Console."
        ),
    ),
    ProviderPreset(
        provider_id="maps",
        name="Maps Bot (Live Traffic + OpenStreetMap)",
        description=(
            "Fused Maps & Live Traffic bot combining TomTom live traffic ETAs/delays "
            "(2,500 req/day free, no card) and OpenRouteService OpenStreetMap routing "
            "(2,000 req/day free, no card). Configure either key or both."
        ),
        icon="map-pin",
        category="utility",
        trust_zone="trusted_local",
        auth_method="api_key",
        optional=True,
        default_display_label="Maps Bot",
        default_transport="stdio",
        default_command=sys.executable,
        default_args=["-m", "alberto.mcps.maps_mcp"],
        secret_fields=[
            ProviderFieldSpec(
                key="TOMTOM_API_KEY",
                label="TomTom API Key (Live Traffic)",
                placeholder="Your TomTom developer API key...",
                required=False,
                secret=True,
                help_text=(
                    "Free at developer.tomtom.com (2,500 req/day, no credit card). "
                    "Enables live traffic ETAs and congestion delays."
                ),
            ),
            ProviderFieldSpec(
                key="ORS_API_KEY",
                label="OpenRouteService API Key (OSM Fallback & Geocoding)",
                placeholder="eyJvcmciOiI1YjNjZTM1OTc4NTExMTAwMDFjZjYyNDgi...",
                required=False,
                secret=True,
                help_text=(
                    "Free at openrouteservice.org (2,000 req/day, no credit card). "
                    "Used for Pelias geocoding and fallback routing."
                ),
            ),
        ],
        setup_hint=(
            "Provide TOMTOM_API_KEY for live traffic ETAs, ORS_API_KEY for OpenStreetMap "
            "routing, or both fused together (TomTom live traffic + ORS fallback)."
        ),
    ),
    ProviderPreset(
        provider_id="open_meteo",
        name="Open-Meteo (Weather & Air Quality)",
        description=(
            "Free live weather, 14-day forecasts, and air quality via Open-Meteo "
            "(zero API key required)."
        ),
        icon="cloud-sun",
        category="utility",
        trust_zone="trusted_local",
        auth_method="none",
        optional=True,
        default_display_label="Weather",
        default_transport="stdio",
        default_command=sys.executable,
        default_args=["-m", "alberto.mcps.openmeteo_mcp"],
        config_fields=[
            ProviderFieldSpec(
                key="DEFAULT_LOCATION",
                label="Default City or Coordinates (Optional)",
                placeholder="e.g. Bengaluru or 12.97,77.59",
                required=False,
                help_text=(
                    "Used automatically when you ask about the weather without naming a city "
                    "(e.g. 'What's the weather today?'). You can still ask about any city in chat."
                ),
            ),
            ProviderFieldSpec(
                key="TEMPERATURE_UNIT",
                label="Temperature Unit (Optional)",
                placeholder="celsius",
                required=False,
                help_text=(
                    "Enter 'celsius' (default, °C) or 'fahrenheit' (°F) for all forecasts "
                    "and current readings."
                ),
            ),
        ],
        setup_hint=(
            "Zero-config built-in Weather & Air Quality bot powered by Open-Meteo "
            "— completely free, no account or API key needed. Both fields below are optional."
        ),
    ),
    ProviderPreset(
        provider_id="web_search",
        name="Web Search & News",
        description=(
            "Fast web search, news headlines, and SSRF-guarded page text extraction "
            "(zero API key required; optional SearXNG, Tavily, or Brave upgrade)."
        ),
        icon="search",
        category="research",
        trust_zone="untrusted_input",
        auth_method="none",
        optional=True,
        default_display_label="Web Search",
        default_transport="stdio",
        default_command=sys.executable,
        default_args=["-m", "alberto.mcps.web_search_mcp"],
        config_fields=[
            ProviderFieldSpec(
                key="SEARXNG_URL",
                label="Self-Hosted SearXNG URL (Optional)",
                placeholder="http://192.168.1.50:8080",
                required=False,
                help_text=(
                    "Optional self-hosted SearXNG base URL. Leave blank to use zero-auth "
                    "DuckDuckGo + Google News RSS."
                ),
            ),
        ],
        secret_fields=[
            ProviderFieldSpec(
                key="TAVILY_API_KEY",
                label="Tavily API Key (Optional)",
                placeholder="tvly-...",
                required=False,
                secret=True,
                help_text="Optional Tavily Search API key for AI-optimized results.",
            ),
            ProviderFieldSpec(
                key="BRAVE_API_KEY",
                label="Brave Search API Key (Optional)",
                placeholder="BSA...",
                required=False,
                secret=True,
                help_text="Optional Brave Search API key.",
            ),
        ],
        setup_hint=(
            "Zero-config built-in Web Search & News bot (DuckDuckGo + Google News RSS). "
            "Optionally supply SearXNG, Tavily, or Brave for higher rate limits."
        ),
    ),
    ProviderPreset(
        provider_id="rss_feeds",
        name="RSS & Atom Feeds",
        description=(
            "Fetch RSS/Atom feeds, build multi-feed digests for Scouts & briefings, "
            "and discover feed URLs (zero API key required)."
        ),
        icon="rss",
        category="research",
        trust_zone="untrusted_input",
        auth_method="none",
        optional=True,
        default_display_label="RSS Feeds",
        default_transport="stdio",
        default_command=sys.executable,
        default_args=["-m", "alberto.mcps.rss_mcp"],
        config_fields=[
            ProviderFieldSpec(
                key="DEFAULT_FEEDS",
                label="Default Feed URLs (Optional)",
                placeholder="https://hnrss.org/frontpage, https://lobste.rs/rss",
                required=False,
                help_text=(
                    "Comma- or newline-separated RSS/Atom URLs used automatically when "
                    "requesting a digest without specifying URLs."
                ),
            ),
        ],
        setup_hint=(
            "Zero-config built-in RSS & Atom reader — ideal for Scouts and morning briefings. "
            "Add default feeds below or pass any feed URL in chat."
        ),
    ),
    ProviderPreset(
        provider_id="markets",
        name="Markets & FX",
        description=(
            "Live currency conversion (Frankfurter ECB), crypto quotes (CoinGecko), "
            "and stock/ETF quotes & history (Yahoo Finance) — zero API key required."
        ),
        icon="trending-up",
        category="finance",
        trust_zone="trusted_local",
        auth_method="none",
        optional=True,
        default_display_label="Markets",
        default_transport="stdio",
        default_command=sys.executable,
        default_args=["-m", "alberto.mcps.markets_mcp"],
        config_fields=[
            ProviderFieldSpec(
                key="DEFAULT_CURRENCY",
                label="Default Currency (Optional)",
                placeholder="USD",
                required=False,
                help_text="3-letter ISO currency code (e.g. USD, INR, EUR, GBP). Defaults to USD.",
            ),
        ],
        setup_hint=(
            "Zero-config built-in FX, Crypto, and Stock/ETF quote bot powered by Frankfurter, "
            "CoinGecko, and Yahoo Finance — completely free with no API key."
        ),
    ),
    ProviderPreset(
        provider_id="wealthfam",
        name="WealthFam (Personal Finance)",
        description=(
            "Household net worth, budgets, spending analytics, mutual funds, FDs/RDs, "
            "EPF/PPF/NPS, loans, and goals via WealthFam MCP."
        ),
        icon="wallet",
        category="finance",
        trust_zone="trusted_local",
        auth_method="bearer",
        optional=True,
        default_display_label="WealthFam",
        default_transport="http",
        default_url="https://mcp.wealthfam.in/mcp",
        default_headers={"Authorization": "Bearer ${WEALTHFAM_MCP_TOKEN}"},
        secret_fields=[
            ProviderFieldSpec(
                key="WEALTHFAM_MCP_TOKEN",
                label="WealthFam MCP Token",
                placeholder="wfam_mcp_...",
                required=True,
                secret=True,
                help_text=(
                    "Read-only personal MCP token from your WealthFam account "
                    "(stored encrypted in vault.db)."
                ),
            ),
        ],
        setup_hint=(
            "Connects to WealthFam (mcp.wealthfam.in/mcp) with 15 read-only household "
            "finance tools — net worth, spending, budgets, investments, loans, and goals."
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
            "Smart-home specialist for lights, climate, sensors, scenes, automations, "
            "dashboards, and diagnostics via ha-mcp."
        ),
        icon="home",
        category="smart_home",
        trust_zone="trusted_local",
        auth_method="none",
        optional=True,
        default_display_label="Home Assistant",
        default_transport="http",
        default_url="${HA_MCP_URL}",
        default_headers={},
        secret_fields=[
            ProviderFieldSpec(
                key="HA_MCP_URL",
                label="HA-MCP Secret URL",
                placeholder="http://homeassistant.local:8123/api/webhook/...",
                required=False,
                secret=True,
                help_text=(
                    "Copy from Home Assistant -> HA-MCP Server -> Configure "
                    "(or http://<host>:9583/private_...). Stored encrypted in vault.db."
                ),
            ),
        ],
        setup_hint=(
            "Connects via ha-mcp (Streamable HTTP) using a Secret URL "
            "(Custom Component / Add-on) or OAuth 2.1 (ha-mcp-oauth)."
        ),
    ),
    ProviderPreset(
        provider_id="iploom",
        name="IPLoom (IPAM & Network Monitor)",
        description=(
            "Read-only home network IPAM & monitoring specialist: online/offline/connected "
            "devices, WAN health, speedtests, DNS/traffic analytics, anomalies, security score, "
            "and monitors."
        ),
        icon="activity",
        category="homelab",
        trust_zone="trusted_local",
        auth_method="bearer",
        optional=True,
        default_display_label="IPLoom Network",
        default_transport="http",
        default_url="http://192.168.0.11:8000/mcp/",
        default_headers={"Authorization": "Bearer ${IPLOOM_API_KEY}"},
        secret_fields=[
            ProviderFieldSpec(
                key="IPLOOM_API_KEY",
                label="IPLoom API Key",
                placeholder="iplm_...",
                required=True,
                secret=True,
                help_text=(
                    "API key from IPLoom -> API Keys (starts with iplm_). "
                    "Stored encrypted in vault.db."
                ),
            ),
        ],
        setup_hint=(
            "Connects to IPLoom's read-only Streamable HTTP MCP endpoint "
            "(http://<iploom-host>:8000/mcp/) with 19 network monitoring & IPAM tools."
        ),
    ),
    ProviderPreset(
        provider_id="invento",
        name="Invento (Electronics Inventory)",
        description=(
            "Home electronics lab inventory specialist: components, storage boxes, "
            "categories, vendors, purchase orders, project builds, and stock usage."
        ),
        icon="cpu",
        category="homelab",
        trust_zone="trusted_local",
        auth_method="api_key",
        optional=True,
        default_display_label="Invento Lab",
        default_transport="http",
        default_url="http://192.168.0.7:8000/mcp",
        default_headers={"X-API-Key": "${INVENTO_API_KEY}"},
        secret_fields=[
            ProviderFieldSpec(
                key="INVENTO_API_KEY",
                label="Invento API Key",
                placeholder="your-invento-api-key",
                required=True,
                secret=True,
                help_text=(
                    "API key sent via the X-API-Key header to Invento's /mcp endpoint. "
                    "Stored encrypted in vault.db."
                ),
            ),
        ],
        setup_hint=(
            "Connects to Invento's Streamable HTTP MCP endpoint "
            "(http://<invento-host>:8000/mcp) using X-API-Key with 36 inventory tools."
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
