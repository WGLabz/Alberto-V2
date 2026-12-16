"""Pure Pydantic models and frontmatter parser for per-agent soul.md files.

Zero DB/IO logic: parses YAML frontmatter (machine-readable traits for the 3D Cyber City
and SoulDirector) + Markdown body (static persona injected below Layer 1).
"""

from __future__ import annotations

import re
from typing import Any, Literal

import yaml  # type: ignore[import-untyped]
from pydantic import BaseModel, Field, field_validator

Chronotype = Literal["early_bird", "day_walker", "night_owl"]
CommuteMode = Literal["walk", "bike", "scooter", "car"]
HomeStyle = Literal["cyber_townhouse", "neon_loft", "archivist_cottage", "minimal_pod"]
AccessoryStyle = Literal["none", "monocle", "visor", "shades", "glasses", "headphones", "antenna"]
SoulDirectorMode = Literal["off", "events_only", "live"]

KNOWN_VENUES: tuple[str, ...] = (
    "bistro",
    "bakery",
    "bookshop",
    "cinema",
    "playground",
    "pool",
    "bench",
    "office_lounge",
    "night_market",
    "arcade",
    "zoo",
    "home",
    "owner_house",
    "scout_town",
    "town_planning_office",
    "central_park",
    "memory_library",
    "art_gallery",
    "artisan_quarter",
    "rooftop_observatory",
    "cyber_gym",
    "zen_garden",
    "music_plaza",
    "river_pier",
    "tech_coffee_lab",
)

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_FRONTMATTER_RE = re.compile(r"^\s*---\s*\r?\n(.*?)\r?\n---\s*(?:\r?\n(.*))?$", re.DOTALL)


class SoulTraits(BaseModel):
    """Structured personality & 3D city traits parsed from soul.md YAML frontmatter."""

    archetype: str = Field(default="citizen", max_length=64)
    accent_color: str = Field(default="#38BDF8")
    chronotype: Chronotype = "day_walker"
    sociability: float = Field(default=0.55, ge=0.0, le=1.0)
    commute_mode: CommuteMode = "walk"
    home_style: HomeStyle = "cyber_townhouse"
    accessory: AccessoryStyle = "none"
    favorite_venues: list[str] = Field(default_factory=lambda: ["bistro", "bookshop", "bench"])
    routine: dict[str, str] = Field(default_factory=dict)
    idle_quips: list[str] = Field(default_factory=list)

    @field_validator("archetype", mode="before")
    @classmethod
    def _validate_archetype(cls, value: Any) -> str:
        s = str(value).strip() if isinstance(value, str) else ""
        return s[:64] if s else "citizen"

    @field_validator("chronotype", mode="before")
    @classmethod
    def _validate_chronotype(cls, value: Any) -> str:
        s = str(value).strip().lower() if isinstance(value, str) else ""
        return s if s in ("early_bird", "day_walker", "night_owl") else "day_walker"

    @field_validator("sociability", mode="before")
    @classmethod
    def _validate_sociability(cls, value: Any) -> float:
        try:
            f = float(value)
            return max(0.0, min(1.0, f))
        except (TypeError, ValueError):
            return 0.55

    @field_validator("commute_mode", mode="before")
    @classmethod
    def _validate_commute_mode(cls, value: Any) -> str:
        s = str(value).strip().lower() if isinstance(value, str) else ""
        return s if s in ("walk", "bike", "scooter", "car") else "walk"

    @field_validator("home_style", mode="before")
    @classmethod
    def _validate_home_style(cls, value: Any) -> str:
        s = str(value).strip().lower() if isinstance(value, str) else ""
        if s in ("cyber_townhouse", "neon_loft", "archivist_cottage", "minimal_pod"):
            return s
        return "cyber_townhouse"

    @field_validator("accessory", mode="before")
    @classmethod
    def _validate_accessory(cls, value: Any) -> str:
        s = str(value).strip().lower() if isinstance(value, str) else ""
        if s in ("none", "monocle", "visor", "shades", "glasses", "headphones", "antenna"):
            return s
        return "none"

    @field_validator("accent_color", mode="before")
    @classmethod
    def _validate_color(cls, value: Any) -> str:
        if isinstance(value, str) and _HEX_COLOR_RE.match(value.strip()):
            return value.strip().upper()
        return "#38BDF8"

    @field_validator("favorite_venues", mode="before")
    @classmethod
    def _validate_venues(cls, value: Any) -> list[str]:
        if not isinstance(value, list):
            return ["bistro", "bookshop", "bench"]
        cleaned = [
            str(v).strip().lower()
            for v in value
            if isinstance(v, str) and str(v).strip().lower() in KNOWN_VENUES
        ]
        return cleaned[:6] if cleaned else ["bistro", "bookshop", "bench"]

    @field_validator("idle_quips", mode="before")
    @classmethod
    def _validate_quips(cls, value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        return [str(q).strip()[:96] for q in value if isinstance(q, str) and str(q).strip()][:8]


class SoulDocument(BaseModel):
    """Parsed soul.md document containing structured traits and static persona body."""

    traits: SoulTraits = Field(default_factory=SoulTraits)
    body: str = ""
    raw: str = ""


class SoulIntent(BaseModel):
    """High-level 3D city behavioral directive emitted by SoulDirector over WebSocket."""

    agent_id: str = Field(min_length=1, max_length=64)
    mood: str = Field(default="calm", max_length=32)
    target_venue: str = Field(default="bistro", max_length=32)
    bubble: str = Field(default="", max_length=96)
    social_with: str | None = Field(default=None, max_length=64)
    stay_sec: int = Field(default=45, ge=12, le=180)

    @field_validator("target_venue", mode="before")
    @classmethod
    def _normalize_venue(cls, value: Any) -> str:
        v = str(value or "bistro").strip().lower()
        return v if v in KNOWN_VENUES else "bistro"


class SoulDirectiveBatch(BaseModel):
    """Batched structured output from a single SoulDirector LLM tick."""

    intents: list[SoulIntent] = Field(default_factory=list)


class SoulDirectorConfig(BaseModel):
    """Runtime settings for the idle-guarded SoulDirector background loop."""

    mode: SoulDirectorMode = "live"
    tick_interval_sec: int = Field(default=50, ge=20, le=300)
    idle_cooldown_sec: int = Field(default=12, ge=3, le=120)
    llm_endpoint_id: str | None = None
    model_name: str | None = None


def parse_soul_md(raw_text: str) -> SoulDocument:
    """Parse soul.md into SoulTraits + Markdown persona body without raising on bad YAML."""
    text = (raw_text or "").strip()
    if not text:
        return SoulDocument(traits=SoulTraits(), body="", raw="")

    match = _FRONTMATTER_RE.match(text)
    if not match:
        return SoulDocument(traits=SoulTraits(), body=text, raw=raw_text)

    yaml_block = match.group(1) or ""
    body = (match.group(2) or "").strip()
    try:
        loaded = yaml.safe_load(yaml_block)
    except yaml.YAMLError:
        loaded = None

    if not isinstance(loaded, dict):
        return SoulDocument(traits=SoulTraits(), body=body or text, raw=raw_text)

    # Filter to known fields and coerce safely via Pydantic
    safe_kwargs: dict[str, Any] = {}
    for key in SoulTraits.model_fields:
        if key in loaded and loaded[key] is not None:
            safe_kwargs[key] = loaded[key]
    try:
        traits = SoulTraits.model_validate(safe_kwargs)
    except Exception:
        traits = SoulTraits()

    return SoulDocument(traits=traits, body=body, raw=raw_text)


def format_soul_prompt_block(raw_soul_md: str) -> str:
    """Format the static Markdown persona body for byte-static injection below Layer 1."""
    doc = parse_soul_md(raw_soul_md)
    body = doc.body.strip()
    if not body:
        return ""
    return f"<agent_soul>\n{body}\n</agent_soul>"


def default_soul_md(agent_id: str, *, name: str = "", summary: str = "") -> str:
    """Generate a clean starter soul.md for newly provisioned user/integration bots."""
    display = name or agent_id
    desc = summary or f"A dedicated specialist citizen of Cyber City ({display})."
    return (
        "---\n"
        "archetype: specialist\n"
        'accent_color: "#38BDF8"\n'
        "chronotype: day_walker\n"
        "sociability: 0.6\n"
        "commute_mode: walk\n"
        "home_style: cyber_townhouse\n"
        "accessory: none\n"
        "favorite_venues: [bistro, bookshop, night_market]\n"
        "idle_quips:\n"
        f'  - "{display} checking in from the boulevard."\n'
        '  - "Ready whenever a task arrives."\n'
        "---\n"
        f"# {display} Soul\n\n"
        f"{desc}\n"
        "Maintain a clear, helpful, and grounded voice that stays true to your domain.\n"
    )
