"""Canonical code-defined Town Registry for Alberto's 3D Cyber City.

Auto-writes `data/control/town_registry.json` on Hub boot (read-only for Owner & soul-agent)
so personality generation always reflects the exact static city layout with zero drift.
"""

from __future__ import annotations

import json
from contextlib import suppress
from pathlib import Path
from typing import Any

from alberto.core.config import Settings, get_settings
from alberto.core.fs import atomic_write_bytes, ensure_secure_dir

TOWN_PLACES: list[dict[str, Any]] = [
    {
        "id": "bistro",
        "name": "Village Bistro",
        "district": "Downtown South",
        "vibe": "cozy social dining",
        "best_chronotypes": ["day_walker", "night_owl"],
        "visit_allowed": True,
        "description": (
            "Warm neighborhood bistro along Main Boulevard for coffee, meals, and lively banter."
        ),
    },
    {
        "id": "bakery",
        "name": "Corner Bakery",
        "district": "Downtown East",
        "vibe": "warm morning pastries",
        "best_chronotypes": ["early_bird", "day_walker"],
        "visit_allowed": True,
        "description": "Fresh bread and espresso spot popular with early risers.",
    },
    {
        "id": "bookshop",
        "name": "Quiet Bookshop",
        "district": "Downtown West",
        "vibe": "reflective & scholarly",
        "best_chronotypes": ["day_walker", "night_owl"],
        "visit_allowed": True,
        "description": "Independent bookshop for thinkers, archivists, and quiet readers.",
    },
    {
        "id": "cinema",
        "name": "Retro Cinema",
        "district": "North-West Boulevard",
        "vibe": "artsy & evening entertainment",
        "best_chronotypes": ["day_walker", "night_owl"],
        "visit_allowed": True,
        "description": "Classic neon-lit cinema showing late-night features and documentaries.",
    },
    {
        "id": "playground",
        "name": "West Park Playground",
        "district": "West Outskirts",
        "vibe": "playful & energetic",
        "best_chronotypes": ["early_bird", "day_walker"],
        "visit_allowed": True,
        "description": "Sunny community playground and green footpath.",
    },
    {
        "id": "pool",
        "name": "Lakeside Pool",
        "district": "East Outskirts",
        "vibe": "relaxed & sunny",
        "best_chronotypes": ["early_bird", "day_walker"],
        "visit_allowed": True,
        "description": "Countryside duck pond and lakeside deck past the Bakery.",
    },
    {
        "id": "bench",
        "name": "Boulevard Benches",
        "district": "Citywide",
        "vibe": "calm people-watching",
        "best_chronotypes": ["early_bird", "day_walker", "night_owl"],
        "visit_allowed": True,
        "description": "Shaded roadside benches for resting and watching city traffic.",
    },
    {
        "id": "office_lounge",
        "name": "Central Office Lounge",
        "district": "Central HQ",
        "vibe": "focused & collaborative",
        "best_chronotypes": ["day_walker"],
        "visit_allowed": True,
        "description": "Modern glass HQ lounge where Master Butler and specialists coordinate.",
    },
    {
        "id": "night_market",
        "name": "Cyber Night Market",
        "district": "North-West Boulevard",
        "vibe": "vibrant neon street food",
        "best_chronotypes": ["night_owl"],
        "visit_allowed": True,
        "description": "Lantern-lit ramen stalls and late-night chatter.",
    },
    {
        "id": "arcade",
        "name": "Cyber Arcade",
        "district": "Midtown South",
        "vibe": "playful & high-energy",
        "best_chronotypes": ["day_walker", "night_owl"],
        "visit_allowed": True,
        "description": "Glowing retro arcade in Midtown.",
    },
    {
        "id": "zoo",
        "name": "City Zoo & Wildlife Sanctuary",
        "district": "Midtown South",
        "vibe": "nature & curiosity",
        "best_chronotypes": ["early_bird", "day_walker"],
        "visit_allowed": True,
        "description": "Expansive wildlife sanctuary with flamingo lagoon and walking trails.",
    },
    {
        "id": "home",
        "name": "Personal Home",
        "district": "Residential",
        "vibe": "private & restful",
        "best_chronotypes": ["early_bird", "day_walker", "night_owl"],
        "visit_allowed": True,
        "description": "Each character's own cottage, loft, or pod.",
    },
    {
        "id": "owner_house",
        "name": "Homevale (Owner & Family City)",
        "district": "East Bank",
        "vibe": "warm family neighborhood",
        "best_chronotypes": ["early_bird", "day_walker"],
        "visit_allowed": True,
        "description": "Family residence across the East River with cafe, veggie market, and park.",
    },
    {
        "id": "scout_town",
        "name": "Scout Town",
        "district": "East Gate Extension",
        "vibe": "exploratory & outdoorsy",
        "best_chronotypes": ["early_bird", "day_walker", "night_owl"],
        "visit_allowed": True,
        "description": (
            "Dedicated residential colony of small houses east of Homevale "
            "where periodic Scouts live."
        ),
    },
    {
        "id": "town_planning_office",
        "name": "Town Planning Office",
        "district": "East Gate Extension",
        "vibe": "architectural & thoughtful",
        "best_chronotypes": ["day_walker"],
        "visit_allowed": True,
        "description": (
            "Dedicated studio of the Town Planner (soul-agent) across Main Boulevard "
            "from Scout Town."
        ),
    },
    {
        "id": "central_park",
        "name": "Grand Central Park",
        "district": "Midtown South",
        "vibe": "lush & social promenade",
        "best_chronotypes": ["early_bird", "day_walker"],
        "visit_allowed": True,
        "description": (
            "Manicured central gazebo, stone footpaths, and flowerbeds "
            "for relaxed strolls and meetups."
        ),
    },
    {
        "id": "art_gallery",
        "name": "Civic Art Gallery",
        "district": "Uptown Avenue",
        "vibe": "creative & contemplative",
        "best_chronotypes": ["day_walker", "night_owl"],
        "visit_allowed": True,
        "description": "Modern civic gallery showcasing cyber-sculptures and quiet exhibits.",
    },
    {
        "id": "artisan_quarter",
        "name": "Artisan Quarter (Toolworks)",
        "district": "West District",
        "vibe": "craftsmanship & tinkering",
        "best_chronotypes": ["early_bird", "day_walker"],
        "visit_allowed": True,
        "description": (
            "Maker studios and MCP relay courtyard where Helper bots build and maintain tools."
        ),
    },
    {
        "id": "rooftop_observatory",
        "name": "Sky Observatory & Stargazing Deck",
        "district": "North-East Parkland",
        "vibe": "stargazing, science & quiet awe",
        "best_chronotypes": ["night_owl", "day_walker"],
        "visit_allowed": True,
        "description": (
            "Domed telescope observatory and holographic star-map deck "
            "overlooking the alpine peaks."
        ),
    },
    {
        "id": "cyber_gym",
        "name": "Neon Fitness & Dojo Studio",
        "district": "East-Bank Boulevard",
        "vibe": "energetic, athletic & disciplined",
        "best_chronotypes": ["early_bird", "day_walker"],
        "visit_allowed": True,
        "description": (
            "Glass-fronted neon fitness studio and dojo east of Homevale "
            "for morning workouts and focus."
        ),
    },
    {
        "id": "zen_garden",
        "name": "Botanical Zen Tea & Koi Garden",
        "district": "North-East Parkland",
        "vibe": "serene, mindful & meditative",
        "best_chronotypes": ["early_bird", "day_walker", "night_owl"],
        "visit_allowed": True,
        "description": (
            "Peaceful timber tea pagoda with raked sand garden, stone lanterns, "
            "and tranquil koi pond."
        ),
    },
    {
        "id": "music_plaza",
        "name": "Neon Amphitheater & Street Stage",
        "district": "East-Bank Leisure Lawn",
        "vibe": "lively, musical & social concerts",
        "best_chronotypes": ["day_walker", "night_owl"],
        "visit_allowed": True,
        "description": (
            "Open-air amphitheater with glowing equalizer stage "
            "for evening concerts and friendly banter."
        ),
    },
    {
        "id": "river_pier",
        "name": "Riverside Boardwalk & Fishing Pier",
        "district": "East Riverbank",
        "vibe": "breezy, scenic & peaceful waterfront",
        "best_chronotypes": ["early_bird", "day_walker", "night_owl"],
        "visit_allowed": True,
        "description": (
            "Timber waterfront boardwalk overlooking the winding East River "
            "for quiet reflection and fishing."
        ),
    },
    {
        "id": "tech_coffee_lab",
        "name": "Roastery & Hackerspace Café",
        "district": "Far-West Campus",
        "vibe": "caffeinated, tinkerer & collaborative",
        "best_chronotypes": ["early_bird", "day_walker", "night_owl"],
        "visit_allowed": True,
        "description": (
            "Industrial espresso roastery across from the Grand Memory Library "
            "for deep work and peer chats."
        ),
    },
    {
        "id": "memory_library",
        "name": "Grand Memory Library",
        "district": "West Campus",
        "vibe": "deep archival knowledge",
        "best_chronotypes": ["day_walker", "night_owl"],
        "visit_allowed": True,
        "description": (
            "Home of the Knowledge Graph, Markdown archive, and Vector Index "
            "with a quiet reading terrace."
        ),
    },
    {
        "id": "post_office",
        "name": "Telegram Post Office",
        "district": "West Boulevard",
        "vibe": "bustling dispatches",
        "best_chronotypes": ["early_bird", "day_walker"],
        "visit_allowed": False,
        "description": "External messaging and courier dispatch hub.",
    },
]


def town_registry_path(settings: Settings | None = None) -> Path:
    cfg = settings or get_settings()
    return cfg.data_dir / "control" / "town_registry.json"


def build_town_registry_payload() -> dict[str, Any]:
    return {
        "version": 2,
        "managed_by": "code",
        "read_only": True,
        "places": TOWN_PLACES,
        "visitable_venue_ids": [p["id"] for p in TOWN_PLACES if p.get("visit_allowed")],
    }


def write_town_registry_json(settings: Settings | None = None) -> Path:
    """Auto-generate `data/control/town_registry.json` from static code definitions."""
    path = town_registry_path(settings)
    ensure_secure_dir(path.parent, mode=0o700)
    payload = build_town_registry_payload()
    atomic_write_bytes(
        path,
        (json.dumps(payload, indent=2) + "\n").encode("utf-8"),
        mode=0o600,
    )
    return path


def read_town_registry_json(settings: Settings | None = None) -> dict[str, Any]:
    """Read `data/control/town_registry.json`, auto-refreshing if missing or stale."""
    path = town_registry_path(settings)
    expected = build_town_registry_payload()
    if not path.exists():
        write_town_registry_json(settings)
    with suppress(Exception):
        data = json.loads(path.read_text(encoding="utf-8"))
        if (
            isinstance(data, dict)
            and data.get("version") == expected["version"]
            and data.get("visitable_venue_ids") == expected["visitable_venue_ids"]
        ):
            return data
        # Auto-refresh stale on-disk registry when new city places are added in code
        write_town_registry_json(settings)
    return expected
