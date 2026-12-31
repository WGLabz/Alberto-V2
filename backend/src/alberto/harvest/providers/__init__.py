"""Registry mapping every OOB catalog `provider_id` to its deterministic Harvester or Skip."""

from __future__ import annotations

from alberto.harvest.providers.base import ProviderHarvester
from alberto.harvest.providers.caldav_imap import CalDavImapHarvester
from alberto.harvest.providers.github import GitHubHarvester
from alberto.harvest.providers.google_calendar import GoogleCalendarHarvester
from alberto.harvest.providers.home_assistant import HomeAssistantHarvester
from alberto.harvest.providers.invento import InventoHarvester
from alberto.harvest.providers.iploom import IPLoomHarvester
from alberto.harvest.providers.notion import NotionHarvester
from alberto.harvest.providers.wealthfam import WealthFamHarvester


class _SkippedProviderHarvester(ProviderHarvester):
    mode = "skip"

    def __init__(self, provider_id: str, reason: str) -> None:
        self.provider_id = provider_id
        self.skip_reason = reason


PROVIDER_REGISTRY: dict[str, ProviderHarvester] = {
    # Active deterministic OOB harvesters (1 file per provider)
    "home_assistant": HomeAssistantHarvester(),
    "iploom": IPLoomHarvester(),
    "google_calendar": GoogleCalendarHarvester(),
    "invento": InventoHarvester(),
    "wealthfam": WealthFamHarvester(),
    "github": GitHubHarvester(),
    "notion": NotionHarvester(),
    "caldav_imap": CalDavImapHarvester(),
    # Explicit skips (fast-changing, stateless, or ownership-only on Person node)
    "gmail": _SkippedProviderHarvester(
        "gmail", "Email inbox not swept; integration ownership linked on Person node"
    ),
    "google_drive": _SkippedProviderHarvester(
        "google_drive", "Drive files not swept; integration ownership linked on Person node"
    ),
    "open_meteo": _SkippedProviderHarvester("open_meteo", "Fast-changing weather telemetry"),
    "maps": _SkippedProviderHarvester("maps", "Stateless routing & geocoding"),
    "web_search": _SkippedProviderHarvester("web_search", "Stateless web search"),
    "rss_feeds": _SkippedProviderHarvester("rss_feeds", "Ephemeral news feeds (handled by Scouts)"),
    "markets": _SkippedProviderHarvester("markets", "Fast-changing market prices"),
    "custom_mcp": _SkippedProviderHarvester("custom_mcp", "Custom MCP without mapper"),
}


def get_provider_harvester(provider_id: str | None) -> ProviderHarvester | None:
    if not provider_id:
        return None
    return PROVIDER_REGISTRY.get(provider_id.strip().lower())


def list_registered_providers() -> list[str]:
    return sorted(PROVIDER_REGISTRY.keys())
