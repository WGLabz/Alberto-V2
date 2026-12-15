"""Self-contained SoulPlannerService for `soul-agent` (Town Planner).

Strictly decoupled from Master Butler and all specialist bots:
- Reads `data/control/town_registry.json` (private town registry)
- Drafts `soul.md` / `personality.md` for any character or household person
- Handles interactive `/souls` chat exclusively with `soul-agent`
- Emits Village events so `soul-agent` commutes to its Town Planning Office while chatting
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from contextlib import suppress
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import SecretStr

from alberto.agents.bots.soul.town_registry import read_town_registry_json, write_town_registry_json
from alberto.core.bot_files import read_bot_prompt_files
from alberto.core.config import Settings
from alberto.core.vault import CredentialVault
from alberto.models.domain.llm import LLMEndpointConfig
from alberto.stores.registry import (
    get_agent_runtime_config,
    get_llm_endpoint,
    list_llm_endpoints,
    register_agent,
)
from alberto.worker.model_factory import ModelFactory

LLMInvoker = Callable[[str, str], Awaitable[str]]


async def seed_builtin_soul_agent(settings: Settings) -> str:
    """Idempotently register `soul-agent` (Town Planner) and sync `town_registry.json`."""
    write_town_registry_json(settings)
    return await register_agent(
        agent_id="soul-agent",
        name="Town Planner",
        role="specialist",
        kind="llm_agent",
        builtin=True,
        category="soul_planner",
        summary=(
            "Dedicated Town Planner & Soul Architect for crafting soul.md and personality.md files."
        ),
        avatar_style="soul_planner",
        trust_zone="trusted_local",
        settings=settings,
    )


class SoulPlannerService:
    """Decoupled Hub-hosted service for `soul-agent` (zero A2A with other agents)."""

    def __init__(
        self,
        settings: Settings,
        *,
        village_bus: Any | None = None,
        llm_invoker: LLMInvoker | None = None,
    ) -> None:
        self._cfg = settings
        self._village_bus = village_bus
        self._llm_invoker = llm_invoker

    def _emit_village(self, event_type: str, payload: dict[str, Any]) -> None:
        if self._village_bus is not None:
            with suppress(Exception):
                self._village_bus.publish(event_type, payload)

    async def _invoke_llm(self, system_prompt: str, user_prompt: str) -> str:
        if self._llm_invoker is not None:
            return await self._llm_invoker(system_prompt, user_prompt)

        reg_db = self._cfg.control_db_path("registry")
        rt = await get_agent_runtime_config(reg_db, "soul-agent")
        ep_row: dict[str, Any] | None = None
        model_name: str | None = None
        if rt and rt.get("llm_endpoint_id"):
            ep_row = await get_llm_endpoint(str(rt["llm_endpoint_id"]), settings=self._cfg)
            model_name = rt.get("model_name")
        if ep_row is None:
            eps = await list_llm_endpoints(self._cfg)
            ep_row = next(
                (e for e in eps if e.get("enabled") and e.get("is_default_master")),
                next((e for e in eps if e.get("enabled")), None),
            )
        if ep_row is None:
            raise RuntimeError("No enabled LLM endpoint configured for Town Planner")

        api_key: SecretStr | None = None
        try:
            vault = CredentialVault.from_settings(self._cfg)
            secret_raw = await vault.get_secret("llm_provider", str(ep_row["id"]), "api_key")
            if secret_raw:
                api_key = SecretStr(secret_raw)
        except Exception:  # noqa: BLE001
            api_key = None
        if api_key is None and str(ep_row["id"]) == self._cfg.default_llm_endpoint_id:
            api_key = self._cfg.default_llm_api_key
        ep = LLMEndpointConfig(
            endpoint_id=str(ep_row["id"]),
            provider_type=str(ep_row["provider_type"]),  # type: ignore[arg-type]
            model_name=model_name
            or str(ep_row.get("default_model") or self._cfg.default_llm_model),
            base_url=str(ep_row["base_url"]) if ep_row.get("base_url") else None,
            api_key=api_key,
            model_params={"temperature": 0.6},
        )
        model = ModelFactory.build_chat_model(ep)
        resp = await model.ainvoke(
            [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
        )
        return str(getattr(resp, "content", resp) or "")

    def _build_system_prompt(self) -> str:
        files = read_bot_prompt_files("soul-agent", settings=self._cfg)
        base_prompt = str(files.get("prompt_md") or "")
        registry = read_town_registry_json(self._cfg)
        compact_places = [
            f"- {p['id']} ({p['name']}, {p['district']}): {p['vibe']} — {p['description']}"
            for p in registry.get("places", [])
            if p.get("visit_allowed")
        ]
        allowed_ids = ", ".join(registry.get("visitable_venue_ids", []))
        return (
            f"{base_prompt.strip()}\n\n"
            "## Strict City Infrastructure Constraints\n"
            f"- Allowed `favorite_venues` IDs ONLY: [{allowed_ids}]\n"
            "- Allowed `chronotype`: early_bird | day_walker | night_owl\n"
            "- Allowed `commute_mode`: walk | bike | scooter | car\n"
            "- Allowed `home_style`: "
            "cyber_townhouse | neon_loft | archivist_cottage | minimal_pod\n"
            "- Allowed `accessory`: "
            "none | monocle | visor | shades | glasses | headphones | antenna\n"
            "- Include a `routine` map for non-working hours "
            "with keys `dawn`, `day`, `dusk`, `night` "
            "(each mapped to ONE valid venue ID from the allowed list above).\n"
            "- Diversify `favorite_venues` and `routine` across both Downtown AND the spacious "
            "Outer-District venues (`zen_garden`, `rooftop_observatory`, `cyber_gym`, "
            "`music_plaza`, `river_pier`, `tech_coffee_lab`, `central_park`, `memory_library`, "
            "`art_gallery`, `artisan_quarter`) "
            "to match the character's role and vibe instead of clustering everyone in `bistro`.\n"
            "- NEVER invent venues, streets, or landmarks "
            "outside the Official Town Registry below.\n\n"
            "## Official Town Registry (Visitable Venues)\n" + "\n".join(compact_places)
        )

    async def generate_soul(
        self,
        *,
        target_name: str,
        target_kind: str,
        context: str = "",
        is_person: bool = False,
    ) -> str:
        """Draft a complete `soul.md` (or `personality.md` for People) using Town Registry."""
        self._emit_village("bot.status_changed", {"agent_id": "soul-agent", "status": "working"})
        try:
            sys_prompt = self._build_system_prompt()
            if is_person:
                user_prompt = (
                    f"Draft a warm, grounded `personality.md` for household person '{target_name}' "
                    f"(role: {target_kind}).\n"
                    f"Context: {context or 'Household member living in Homevale.'}\n"
                    "Reference real venues from the Town Registry that fit their interests. "
                    "Return ONLY the Markdown content."
                )
            else:
                user_prompt = (
                    f"Draft an exhaustive, deeply detailed `soul.md` for character '{target_name}' "
                    f"(type: {target_kind}).\n"
                    f"Context / role: {context or 'Active citizen of Alberto Cyber City.'}\n"
                    "Return ONLY the raw `soul.md` starting with `---` YAML frontmatter "
                    "(including `routine: {dawn, day, dusk, night}`) and using ONLY valid venue "
                    "IDs from the Official Town Registry. Include rich backstory, domain "
                    "philosophy, 5+ signature phrases, nuanced demeanor under pressure, vivid "
                    "dawn/day/dusk/night city life across real Town Registry venues, memorable "
                    "quirks, and social dynamics with other residents."
                )
            raw = await self._invoke_llm(sys_prompt, user_prompt)
            cleaned = raw.strip()
            if cleaned.startswith("```"):
                cleaned = re.sub(r"^```[a-zA-Z]*\n?", "", cleaned)
                cleaned = re.sub(r"\n?```$", "", cleaned).strip()
            return cleaned
        finally:
            self._emit_village("bot.status_changed", {"agent_id": "soul-agent", "status": "online"})

    async def chat(
        self,
        *,
        message: str,
        target_id: str | None = None,
        target_name: str | None = None,
        target_kind: str | None = None,
        current_content: str = "",
        history: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        """Interactive chat on `/souls` with `soul-agent` (commutes to Town Planning Office)."""
        self._emit_village("bot.status_changed", {"agent_id": "soul-agent", "status": "working"})
        try:
            sys_prompt = self._build_system_prompt()
            hist_lines = []
            for h in (history or [])[-8:]:
                role = h.get("role", "user")
                text = h.get("content", "")
                if text:
                    hist_lines.append(f"{role.upper()}: {text}")
            hist_block = ("\n".join(hist_lines) + "\n\n") if hist_lines else ""
            target_block = ""
            if target_name or target_id:
                target_block = (
                    f"Currently selected subject: {target_name or target_id} "
                    f"(id={target_id}, type={target_kind or 'agent'})\n"
                    f"Current file content:\n```\n{current_content[:3000]}\n```\n\n"
                )
            user_prompt = (
                f"{target_block}{hist_block}"
                f"OWNER: {message.strip()}\n\n"
                "Reply helpfully as the Town Planner. If the Owner asks you to draft or rewrite "
                "the soul/personality file, include the complete updated file inside a single "
                "```markdown ... ``` block so the UI can offer a one-click "
                "'Apply to Editor' button."
            )
            reply = await self._invoke_llm(sys_prompt, user_prompt)
            # Extract optional fenced markdown draft for one-click apply
            draft_match = re.search(r"```(?:markdown|md|yaml)?\r?\n(.*?)\r?\n```", reply, re.DOTALL)
            suggested_content = draft_match.group(1).strip() if draft_match else None
            return {
                "reply": reply.strip(),
                "suggested_content": suggested_content,
                "registry_venues": len(read_town_registry_json(self._cfg).get("places", [])),
            }
        finally:
            self._emit_village("bot.status_changed", {"agent_id": "soul-agent", "status": "online"})
