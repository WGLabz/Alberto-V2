"""Decoupled Town Planner & Soul Architect module (`soul-agent`)."""

from alberto.agents.bots.soul.service import SoulPlannerService, seed_builtin_soul_agent
from alberto.agents.bots.soul.town_registry import (
    TOWN_PLACES,
    read_town_registry_json,
    write_town_registry_json,
)

__all__ = [
    "TOWN_PLACES",
    "SoulPlannerService",
    "read_town_registry_json",
    "seed_builtin_soul_agent",
    "write_town_registry_json",
]
