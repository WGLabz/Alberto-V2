"""Idle-guarded background LLM SoulDirector for the 3D Cyber City.

Reads each agent's soul.md traits + persona, waits for chat idleness and at least
one active Village WebSocket viewer, runs a single compact batched LLM call, and
publishes structured `agent.soul_intent` directives to VillageEventBus.

Zero tools, zero Vault credentials, zero sibling tokens — strictly cosmetic city life.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import SecretStr

from alberto.api.v1.village_ws import VillageEventBus
from alberto.core.bot_files import append_bot_journal_entry, read_bot_soul
from alberto.core.config import Settings
from alberto.core.logging import get_logger
from alberto.core.user_files import read_user_personality
from alberto.core.vault import CredentialVault
from alberto.models.domain.llm import LLMEndpointConfig
from alberto.models.soul import (
    KNOWN_VENUES,
    SoulDirectiveBatch,
    SoulDirectorConfig,
    SoulIntent,
)
from alberto.stores.auth import list_users as repo_list_users
from alberto.stores.registry import get_llm_endpoint
from alberto.stores.registry import list_agents as repo_list_agents
from alberto.worker.model_factory import ModelFactory

logger = get_logger(__name__)

LLMInvoker = Callable[[str, str], Awaitable[str]]

_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)

# Byte-static system prompt (derived from KNOWN_VENUES at import time for oMLX KV-cache reuse)
_KNOWN_VENUES_PIPE = "|".join(KNOWN_VENUES)
_SOUL_DIRECTOR_SYSTEM_PROMPT = (
    "You are the Cyber City Soul Director. Given short soul profiles of AI agents "
    "and the current city context, output ONLY valid JSON matching:\n"
    '{"intents":[{"agent_id":"...","mood":"calm|curious|energized|reflective|playful|focused",'
    f'"target_venue":"{_KNOWN_VENUES_PIPE}",'
    '"bubble":"short in-character thought or banter line under 65 chars",'
    '"social_with":"optional agent_id or null",'
    '"stay_sec":45}]}\n'
    "Pick 2 to 4 agents per tick. "
    "Match their chronotype, favorite_venues, routine, and personality. "
    "When an agent has a `routine` venue for the current phase (dawn/day/dusk/night), "
    "follow it ~75% of the time "
    "and add subtle ~25% spontaneity (e.g., visiting another favorite venue or socializing). "
    "At night, early_bird and day_walker agents and household residents naturally sleep at home "
    "unless actively working; "
    "favor night_owl agents for late-night venues (night_market, rooftop_observatory, "
    "tech_coffee_lab, arcade, zen_garden). "
    "music_plaza (Neon Amphitheater) hosts live shows in the evening (dusk) only — "
    "never schedule agents there during dawn, day, or night. "
    "Occasionally pair 2 agents at the same venue (bistro, night_market, arcade, zoo, bookshop, "
    "music_plaza, zen_garden, tech_coffee_lab, or river_pier) with social_with pointing to each "
    "other and a witty 2-line "
    "cosmetic banter exchange in their bubbles. "
    "Keep bubbles grounded and concise. Never include markdown fences or extra text."
)


def _compute_city_phase_label(now_utc: datetime | None = None) -> tuple[str, str]:
    """Compute a lightweight 10-minute cycle phase and season hint for the director."""
    dt = now_utc or datetime.now(UTC)
    month = dt.month
    if month in (3, 4, 5):
        season = "spring"
    elif month in (6, 7, 8):
        season = "summer"
    elif month in (9, 10, 11):
        season = "autumn"
    else:
        season = "winter"
    # 10-minute (600s) compressed day cycle
    cycle_frac = (dt.timestamp() % 600.0) / 600.0
    hour = cycle_frac * 24.0
    if 5.5 <= hour < 7.5:
        phase = "dawn"
    elif 7.5 <= hour < 17.5:
        phase = "day"
    elif 17.5 <= hour < 20.0:
        phase = "dusk"
    else:
        phase = "night"
    return phase, season


class SoulDirector:
    """Idle-guarded background director that pushes `agent.soul_intent` events over WS."""

    def __init__(
        self,
        *,
        settings: Settings,
        village_bus: VillageEventBus,
        vault: CredentialVault | None = None,
        config: SoulDirectorConfig | None = None,
        llm_invoker: LLMInvoker | None = None,
    ) -> None:
        self._settings = settings
        self._bus = village_bus
        self._vault = vault
        self._config = config or SoulDirectorConfig()
        self._llm_invoker = llm_invoker

        self._active_chats: int = 0
        self._last_chat_end_monotonic: float = 0.0
        self._client_clock_phase: str | None = None
        self._client_clock_season: str | None = None
        self._client_clock_monotonic: float = 0.0
        self._loop_task: asyncio.Task[None] | None = None
        self._inflight_llm_task: asyncio.Task[str] | None = None
        self._reaction_task: asyncio.Task[None] | None = None
        self._last_intents: dict[str, dict[str, Any]] = {}
        self._last_journal_monotonic: dict[str, float] = {}
        self._tick_count: int = 0
        self._last_tick_ts: str | None = None
        self._last_error: str | None = None

    @property
    def config(self) -> SoulDirectorConfig:
        return self._config

    @property
    def last_intents(self) -> dict[str, dict[str, Any]]:
        return dict(self._last_intents)

    def update_config(self, patch: dict[str, Any]) -> SoulDirectorConfig:
        merged = self._config.model_dump()
        for k, v in patch.items():
            if k in merged and v is not None:
                merged[k] = v
            elif k in ("llm_endpoint_id", "model_name") and k in patch:
                merged[k] = v
        self._config = SoulDirectorConfig.model_validate(merged)
        if self._config.mode == "off":
            self._cancel_inflight()
        return self._config

    def status_snapshot(self) -> dict[str, Any]:
        return {
            **self._config.model_dump(mode="json"),
            "active_viewers": self._bus.subscriber_count,
            "active_chats": self._active_chats,
            "running": self._loop_task is not None and not self._loop_task.done(),
            "tick_count": self._tick_count,
            "last_tick_ts": self._last_tick_ts,
            "last_error": self._last_error,
        }

    def notify_chat_start(self) -> None:
        """Called when any user chat turn starts: immediately yield & cancel in-flight LLM."""
        self._active_chats += 1
        self._cancel_inflight()

    def notify_chat_end(self) -> None:
        """Called when a user chat turn ends: starts the idle cooldown timer."""
        self._active_chats = max(0, self._active_chats - 1)
        if self._active_chats == 0:
            self._last_chat_end_monotonic = time.monotonic()

    def notify_chat_completed(self, agent_id: str, note: str = "") -> None:
        """Schedule a gentle post-chat reaction after idle cooldown if viewers are watching."""
        if self._config.mode == "off" or self._bus.subscriber_count <= 0:
            return
        if self._reaction_task is not None and not self._reaction_task.done():
            self._reaction_task.cancel()

        async def _deferred() -> None:
            try:
                await asyncio.sleep(float(self._config.idle_cooldown_sec))
                await self.tick_once(
                    trigger="chat_completed",
                    focus_agent_id=agent_id,
                    context_note=note[:120],
                )
            except asyncio.CancelledError:
                return
            except Exception as exc:
                self._last_error = str(exc)
                logger.debug("soul_director.reaction_skipped", error=str(exc))

        self._reaction_task = asyncio.create_task(_deferred())

    def _cancel_inflight(self) -> None:
        if self._inflight_llm_task is not None and not self._inflight_llm_task.done():
            self._inflight_llm_task.cancel()

    def start(self) -> None:
        if self._loop_task is None or self._loop_task.done():
            self._loop_task = asyncio.create_task(self._run_loop())

    async def stop(self) -> None:
        self._cancel_inflight()
        if self._reaction_task is not None and not self._reaction_task.done():
            self._reaction_task.cancel()
        if self._loop_task is not None and not self._loop_task.done():
            self._loop_task.cancel()
            try:
                await self._loop_task
            except asyncio.CancelledError:
                pass
        self._loop_task = None

    def update_city_clock(
        self,
        *,
        phase: str | None = None,
        season: str | None = None,
    ) -> None:
        """Record the active frontend CityClock phase/season so SoulDirector stays in sync."""
        p = str(phase or "").strip().lower()
        s = str(season or "").strip().lower()
        if p in ("dawn", "day", "dusk", "night"):
            self._client_clock_phase = p
            self._client_clock_monotonic = time.monotonic()
        if s in ("spring", "summer", "autumn", "winter"):
            self._client_clock_season = s
            self._client_clock_monotonic = time.monotonic()

    def _resolve_city_phase_and_season(self) -> tuple[str, str]:
        fallback_phase, fallback_season = _compute_city_phase_label()
        if (
            self._client_clock_monotonic > 0.0
            and (time.monotonic() - self._client_clock_monotonic) <= 300.0
        ):
            return (
                self._client_clock_phase or fallback_phase,
                self._client_clock_season or fallback_season,
            )
        return fallback_phase, fallback_season

    def _is_chat_idle(self, *, now_monotonic: float | None = None) -> bool:
        if self._active_chats > 0:
            return False
        now = now_monotonic if now_monotonic is not None else time.monotonic()
        if self._last_chat_end_monotonic <= 0.0:
            return True
        return (now - self._last_chat_end_monotonic) >= float(self._config.idle_cooldown_sec)

    async def _run_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(float(self._config.tick_interval_sec))
                if self._config.mode != "live":
                    continue
                try:
                    await self.tick_once(trigger="ambient")
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self._last_error = str(exc)
                    logger.debug("soul_director.tick_failed", error=str(exc))
        except asyncio.CancelledError:
            return

    async def _resolve_llm_config(self) -> LLMEndpointConfig:
        endpoint_id = self._config.llm_endpoint_id or self._settings.default_llm_endpoint_id
        ep = await get_llm_endpoint(endpoint_id, settings=self._settings)
        if ep is None:
            return LLMEndpointConfig(
                endpoint_id=endpoint_id,
                provider_type=self._settings.default_llm_provider,  # type: ignore[arg-type]
                model_name=self._config.model_name or self._settings.default_llm_model,
                base_url=self._settings.default_llm_base_url,
                api_key=self._settings.default_llm_api_key,
                model_params={"temperature": 0.7, "max_tokens": 380},
            )
        api_key: SecretStr | None = None
        if self._vault is not None:
            try:
                secret = await self._vault.get_secret("llm_provider", str(ep["id"]), "api_key")
                if secret:
                    api_key = SecretStr(secret)
            except Exception:
                api_key = None
        if api_key is None and endpoint_id == self._settings.default_llm_endpoint_id:
            api_key = self._settings.default_llm_api_key
        return LLMEndpointConfig(
            endpoint_id=str(ep["id"]),
            provider_type=str(ep["provider_type"]),  # type: ignore[arg-type]
            model_name=self._config.model_name or str(ep["default_model"]),
            base_url=str(ep["base_url"]) if ep.get("base_url") else None,
            api_key=api_key,
            model_params={"temperature": 0.7, "max_tokens": 380},
        )

    async def _invoke_llm(self, system_prompt: str, user_prompt: str) -> str:
        if self._llm_invoker is not None:
            return await self._llm_invoker(system_prompt, user_prompt)
        llm_cfg = await self._resolve_llm_config()
        model = ModelFactory.build_chat_model(llm_cfg)
        resp = await asyncio.wait_for(
            model.ainvoke(
                [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
            ),
            timeout=15.0,
        )
        content = getattr(resp, "content", "")
        if isinstance(content, list):
            return "".join(
                str(part.get("text", "")) if isinstance(part, dict) else str(part)
                for part in content
            )
        return str(content or "")

    def _parse_batch(self, raw_text: str, valid_agent_ids: set[str]) -> list[SoulIntent]:
        text = (raw_text or "").strip()
        if not text:
            return []
        match = _JSON_BLOCK_RE.search(text)
        if not match:
            return []
        try:
            payload = json.loads(match.group(0))
            batch = SoulDirectiveBatch.model_validate(payload)
        except Exception:
            return []
        out: list[SoulIntent] = []
        for item in batch.intents:
            if item.agent_id not in valid_agent_ids:
                continue
            if item.social_with and item.social_with not in valid_agent_ids:
                item.social_with = None
            out.append(item)
        return out

    async def tick_once(
        self,
        *,
        trigger: str = "ambient",
        focus_agent_id: str | None = None,
        context_note: str = "",
        now_monotonic: float | None = None,
    ) -> list[SoulIntent]:
        """Run one guarded SoulDirector tick and publish resulting intents over WS."""
        if self._config.mode == "off":
            return []
        if trigger == "ambient" and self._config.mode != "live":
            return []
        if self._bus.subscriber_count <= 0:
            return []
        if not self._is_chat_idle(now_monotonic=now_monotonic):
            return []

        agents = await repo_list_agents(self._settings)
        if not agents:
            return []

        phase, season = self._resolve_city_phase_and_season()
        valid_ids: set[str] = set()
        resident_ids: set[str] = set()
        profile_lines: list[str] = []
        for row in agents:
            aid = str(row.get("id") or "")
            if not aid:
                continue
            status = str(row.get("status") or "online").lower()
            if status in ("disabled", "stopped"):
                continue
            try:
                doc = read_bot_soul(aid, settings=self._settings)
                t = doc.traits
                # At night, daytime chronotypes sleep unless actively working or explicitly focused
                if (
                    phase == "night"
                    and t.chronotype in ("early_bird", "day_walker")
                    and status != "working"
                    and aid != focus_agent_id
                ):
                    continue
                valid_ids.add(aid)
                venues = ",".join(t.favorite_venues[:4])
                routine_venue = t.routine.get(phase, "")
                routine_str = f", routine({phase})={routine_venue}" if routine_venue else ""
                prev = self._last_intents.get(aid)
                prev_str = ""
                if prev:
                    p_venue = prev.get("target_venue") or ""
                    p_mood = prev.get("mood") or ""
                    p_social = prev.get("social_with")
                    social_tag = f"+{p_social}" if p_social else ""
                    if p_venue:
                        prev_str = f", last={p_venue}({p_mood}{social_tag})"
                persona_hint = (doc.body.splitlines()[0] if doc.body else "").strip()[:70]
                profile_lines.append(
                    f"- {aid} ({row.get('name', aid)}): archetype={t.archetype}, "
                    f"chronotype={t.chronotype}, sociability={t.sociability:.2f}, "
                    f"fav=[{venues}]{routine_str}{prev_str}, note={persona_hint}"
                )
            except Exception:
                valid_ids.add(aid)
                profile_lines.append(f"- {aid} ({row.get('name', aid)}): archetype=citizen")

        # Load active household residents (asleep indoors at night, omitted from night prompts)
        resident_lines: list[str] = []
        if phase != "night":
            with suppress(Exception):
                auth_db = self._settings.control_db_path("auth")
                if auth_db.is_file():
                    for u in await repo_list_users(auth_db):
                        if not u.get("is_active", 1):
                            continue
                        uid = str(u.get("id") or "")
                        if not uid:
                            continue
                        valid_ids.add(uid)
                        resident_ids.add(uid)
                        disp = str(u.get("display_name") or u.get("username") or uid)
                        rel = str(u.get("relationship_label") or u.get("role") or "resident")
                        pers = read_user_personality(uid, self._settings).strip()
                        pers_hint = " ".join(pers.splitlines()[:2]).strip()[:80]
                        resident_lines.append(
                            f"- {uid} ({disp}): role={rel}, "
                            f"school_or_work={u.get('school_or_work') or 'home'}, "
                            f"personality={pers_hint or 'friendly household member'}"
                        )

        if not profile_lines and not resident_lines:
            return []

        focus_line = f"Focus agent: {focus_agent_id}. " if focus_agent_id else ""
        note_line = f"Recent event: {context_note}. " if context_note else ""
        residents_block = (
            "\nHousehold Residents (Homevale Family City — Master may visit owner_house):\n"
            + "\n".join(resident_lines[:8])
            if resident_lines
            else ""
        )
        user_prompt = (
            f"City time phase: {phase} | Season: {season} | Trigger: {trigger}\n"
            f"{focus_line}{note_line}\n"
            f"Valid venues: {', '.join(KNOWN_VENUES)}\n"
            "Agents:\n" + "\n".join(profile_lines[:24]) + residents_block
        )

        # Re-check chat idleness right before firing LLM call
        if not self._is_chat_idle(now_monotonic=now_monotonic):
            return []

        self._inflight_llm_task = asyncio.create_task(
            self._invoke_llm(_SOUL_DIRECTOR_SYSTEM_PROMPT, user_prompt)
        )
        try:
            raw_reply = await self._inflight_llm_task
        except asyncio.CancelledError:
            # Aborted because user started chatting — exit cleanly
            return []
        finally:
            self._inflight_llm_task = None

        # If a chat started while parsing, still discard to avoid noise
        if self._active_chats > 0:
            return []

        intents = self._parse_batch(raw_reply, valid_ids)
        self._tick_count += 1
        self._last_tick_ts = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        self._last_error = None

        now_m = time.monotonic()
        hhmm = datetime.now(UTC).strftime("%H:%M")
        for intent in intents:
            data = intent.model_dump(mode="json")
            data["trigger"] = trigger
            self._last_intents[intent.agent_id] = data
            self._bus.publish("agent.soul_intent", data)
            # Record a concise reflection in data/bots/<id>/journal.md (bots only, never residents)
            if intent.agent_id in resident_ids:
                continue
            last_j = self._last_journal_monotonic.get(intent.agent_id, 0.0)
            if intent.bubble and (now_m - last_j) >= 300.0:
                self._last_journal_monotonic[intent.agent_id] = now_m
                partner = f" with {intent.social_with}" if intent.social_with else ""
                with suppress(Exception):
                    append_bot_journal_entry(
                        intent.agent_id,
                        f"[{hhmm} · {intent.mood} · {intent.target_venue}{partner}] "
                        f"{intent.bubble}",
                        settings=self._settings,
                    )
        return intents
