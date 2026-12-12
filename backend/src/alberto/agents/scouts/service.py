"""Hub-hosted ScoutService: periodic non-chat integration scouts.

Flow:
  Cron (DeterministicScheduler) -> ScoutService.run_scout(scout_id)
    1. Wait for chat_idle_event (non-dry-run) so oMLX isn't contested
    2. Emit Village edge Scout -> Integration Bot
    3. Query Integration Bot via Hub A2A (hub.ask_bot)
    4. Diff-check payload hash (skip LLM if diff_only & unchanged)
    5. Analyze via Scout's configured LLM (agent_runtime_configs) + prompt.md
    6. Notify Butler (respecting quiet hours) & publish scout.memory_candidate -> memory-agent
    7. Record run in scout_runs (capped at 20) & update consecutive_failures (3-strike alert)
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import SecretStr

from alberto.core.bot_files import read_bot_prompt_files
from alberto.core.config import Settings
from alberto.core.ids import new_ulid
from alberto.core.logging import get_logger
from alberto.core.vault import CredentialVault
from alberto.models.domain.llm import LLMEndpointConfig
from alberto.stores.automation import (
    get_scout,
    record_scout_run,
    update_scout,
)
from alberto.stores.registry import (
    get_agent_runtime_config,
    get_llm_endpoint,
    list_llm_endpoints,
)
from alberto.worker.model_factory import ModelFactory

logger = get_logger(__name__)

LLMInvoker = Callable[[str, str], Awaitable[str]]
_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)

_SCOUT_ANALYSIS_SYSTEM_PROMPT = (
    "You are a non-chat Alberto Scout analyzing fresh data fetched from a user's integration. "
    "Follow the Scout's instructions carefully and output ONLY valid JSON matching:\n"
    '{"notify_butler": false, "butler_summary": "", "memory_candidate": null, "summary": ""}\n'
    "Rules:\n"
    "- notify_butler: true ONLY if something is actionable, urgent, or matches the user's alert criteria.\n"
    "- butler_summary: concise 1-2 sentence briefing for Master Butler if notify_butler is true.\n"
    "- memory_candidate: concise durable personal facts/entities/preferences worth remembering long-term "
    "(e.g., devices in rooms, recurring commitments, active projects), or null if only transient telemetry.\n"
    "- summary: short 1-line run summary (<= 140 chars).\n"
    "Never include markdown fences or extra text."
)

_SOUL_GEN_SYSTEM_PROMPT = (
    "You are Master Butler creating a soul.md personality file for a new non-chat Scout "
    "living in Scout Town of Alberto's 3D Cyber City. Output ONLY valid Markdown starting with "
    "YAML frontmatter delimited by --- lines containing:\n"
    "archetype, accent_color (hex #RRGGBB), chronotype (early_bird|day_walker|night_owl), "
    "sociability (0.0-1.0), commute_mode (walk|bike|scooter), home_style (archivist_cottage|minimal_pod), "
    "accessory (none|visor|shades|glasses|headphones|antenna), "
    "favorite_venues (list including scout_town and 2 other venues from: bistro, bakery, bookshop, "
    "night_market, arcade, zoo, bench, playground), idle_quips (3 short in-character lines <= 55 chars).\n"
    "After the closing ---, write a 2-3 sentence persona description matching the Scout's name and domain."
)


def _iso_utc(dt: datetime | None = None) -> str:
    return (dt or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _in_quiet_hours(quiet_hours_json: str | None, timezone: str = "UTC", now_utc: datetime | None = None) -> bool:
    if not quiet_hours_json:
        return False
    try:
        cfg = json.loads(quiet_hours_json)
    except Exception:  # noqa: BLE001
        return False
    if not isinstance(cfg, dict) or not cfg.get("enabled"):
        return False
    start_s = str(cfg.get("start") or "22:00")
    end_s = str(cfg.get("end") or "07:00")
    try:
        sh, sm = (int(x) for x in start_s.split(":", 1))
        eh, em = (int(x) for x in end_s.split(":", 1))
        tz = ZoneInfo(timezone or "UTC")
        local_dt = (now_utc or datetime.now(UTC)).astimezone(tz)
        cur_m = local_dt.hour * 60 + local_dt.minute
        start_m = sh * 60 + sm
        end_m = eh * 60 + em
        if start_m <= end_m:
            return start_m <= cur_m < end_m
        return cur_m >= start_m or cur_m < end_m
    except Exception:  # noqa: BLE001
        return False


def _parse_analysis_json(raw: str) -> dict[str, Any]:
    text = raw.strip()
    m = _JSON_BLOCK_RE.search(text)
    if m:
        text = m.group(0)
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return {
                "notify_butler": bool(data.get("notify_butler", False)),
                "butler_summary": str(data.get("butler_summary") or "").strip(),
                "memory_candidate": (
                    str(data.get("memory_candidate")).strip()
                    if data.get("memory_candidate")
                    else None
                ),
                "summary": str(data.get("summary") or "").strip()[:180],
            }
    except Exception:  # noqa: BLE001
        pass
    return {
        "notify_butler": False,
        "butler_summary": "",
        "memory_candidate": None,
        "summary": raw.strip()[:180] or "Scout analysis completed.",
    }


class ScoutService:
    """Hub-hosted runner for non-chat periodic Scouts."""

    def __init__(
        self,
        settings: Settings,
        *,
        hub: Any,
        event_bus: Any | None = None,
        village_bus: Any | None = None,
        chat_idle_event: asyncio.Event | None = None,
        llm_invoker: LLMInvoker | None = None,
    ) -> None:
        self._cfg = settings
        self._hub = hub
        self._event_bus = event_bus
        self._village_bus = village_bus
        self._chat_idle_event = chat_idle_event
        self._llm_invoker = llm_invoker
        self._run_locks: dict[str, asyncio.Lock] = {}

    def _lock_for(self, scout_id: str) -> asyncio.Lock:
        lock = self._run_locks.get(scout_id)
        if lock is None:
            lock = asyncio.Lock()
            self._run_locks[scout_id] = lock
        return lock

    async def _invoke_llm(self, scout_id: str, system_prompt: str, user_prompt: str) -> str:
        if self._llm_invoker is not None:
            return await self._llm_invoker(system_prompt, user_prompt)

        reg_db = self._cfg.control_db_path("registry")
        rt = await get_agent_runtime_config(reg_db, scout_id)
        ep_row: dict[str, Any] | None = None
        model_name: str | None = None
        if rt and rt.get("llm_endpoint_id"):
            ep_row = await get_llm_endpoint(str(rt["llm_endpoint_id"]), settings=self._cfg)
            model_name = rt.get("model_name")
        if ep_row is None:
            eps = await list_llm_endpoints(self._cfg)
            ep_row = next(
                (e for e in eps if e.get("enabled") and e.get("is_default_specialist")),
                next((e for e in eps if e.get("enabled") and e.get("is_default_master")), None),
            )
        if ep_row is None:
            raise RuntimeError("No enabled LLM endpoint configured for Scout analysis")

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
            model_name=model_name or str(ep_row.get("default_model") or self._cfg.default_llm_model),
            base_url=str(ep_row["base_url"]) if ep_row.get("base_url") else None,
            api_key=api_key,
            model_params={"temperature": 0.2},
        )
        model = ModelFactory.build_chat_model(ep)
        resp = await model.ainvoke(
            [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
        )
        return str(getattr(resp, "content", resp) or "")

    async def generate_soul_with_butler(
        self,
        *,
        name: str,
        target_integration_bot_id: str,
        prompt: str = "",
    ) -> str:
        """Ask Master Butler (or LLM fallback) to draft a unique soul.md for a Scout."""
        instruction = (
            f"Draft a soul.md personality file for a new Alberto Scout named '{name}'.\n"
            f"Target integration bot: {target_integration_bot_id}\n"
            f"Scout mission prompt: {prompt or 'Periodic monitoring and syncing.'}\n"
            "Return ONLY the raw soul.md content starting with --- frontmatter."
        )
        try:
            state = await self._hub.resolve_agent_state("master")
            if state in ("online", "sleeping") and self._llm_invoker is None:
                res = await self._hub.ask_bot(
                    target_agent_id="master",
                    instruction=f"{_SOUL_GEN_SYSTEM_PROMPT}\n\n{instruction}",
                    caller_agent_id="master",
                    caller_role="master",
                    hop_count=0,
                    context_id=f"scout_soul_{new_ulid('sl')}",
                )
                reply = str(res.get("reply") or "").strip()
                if "---" in reply:
                    return reply
        except Exception as exc:  # noqa: BLE001
            logger.warning("scout_soul_butler_fallback", error=str(exc))

        raw = await self._invoke_llm("master", _SOUL_GEN_SYSTEM_PROMPT, instruction)
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```[a-zA-Z]*\n?", "", cleaned)
            cleaned = re.sub(r"\n?```$", "", cleaned).strip()
        return cleaned

    def _emit_village(self, event_type: str, payload: dict[str, Any]) -> None:
        if self._village_bus is not None:
            try:
                self._village_bus.publish(event_type, payload)
            except Exception:  # noqa: BLE001
                pass

    async def run_scout(
        self,
        scout_id: str,
        *,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Execute a Scout run (or dry-run test) against its target integration bot."""
        auto_db = self._cfg.control_db_path("automation")
        scout = await get_scout(auto_db, scout_id)
        if scout is None:
            raise ValueError(f"Scout not found: {scout_id}")

        async with self._lock_for(scout_id):
            if not dry_run and self._chat_idle_event is not None:
                await self._chat_idle_event.wait()

            t0 = time.monotonic()
            started_at = _iso_utc()
            run_id = new_ulid("srn")
            target_bot = str(scout["target_integration_bot_id"])
            fetch_prompt = str(scout.get("fetch_prompt") or "").strip() or (
                "Provide a concise current status and inventory summary."
            )
            bot_files = read_bot_prompt_files(scout_id, settings=self._cfg)
            prompt_md = str(bot_files.get("prompt_md") or "")

            self._emit_village(
                "edge.started",
                {
                    "from_agent_id": scout_id,
                    "to_agent_id": target_bot,
                    "label": f"Scout: {scout['name']}",
                    "kind": "scout",
                },
            )
            try:
                bot_res = await self._hub.ask_bot(
                    target_agent_id=target_bot,
                    instruction=fetch_prompt,
                    caller_agent_id=scout_id,
                    caller_role="master",
                    hop_count=0,
                    context_id=f"scout_{scout_id}_{run_id}",
                )
                fetched_text = str(bot_res.get("reply") or "").strip()
            except Exception as exc:  # noqa: BLE001
                duration_ms = int((time.monotonic() - t0) * 1000)
                err_msg = str(exc)[:300]
                self._emit_village(
                    "edge.completed",
                    {"from_agent_id": scout_id, "to_agent_id": target_bot, "status": "error"},
                )
                if not dry_run:
                    fails = int(scout.get("consecutive_failures") or 0) + 1
                    await update_scout(
                        auto_db,
                        scout_id,
                        last_run_at=started_at,
                        last_run_status="error",
                        last_run_summary=f"Error: {err_msg}",
                        consecutive_failures=fails,
                    )
                    await record_scout_run(
                        auto_db,
                        run_id=run_id,
                        scout_id=scout_id,
                        started_at=started_at,
                        duration_ms=duration_ms,
                        status="error",
                        diff_changed=False,
                        butler_notified=(fails == 3),
                        memory_submitted=False,
                        summary=f"Failed to query {target_bot}",
                        error=err_msg,
                    )
                    if fails == 3 and self._event_bus is not None:
                        self._event_bus.publish(
                            "agent.alert",
                            publisher_id=scout_id,
                            payload={
                                "severity": "warning",
                                "summary": (
                                    f"Scout '{scout['name']}' failed 3 times in a row "
                                    f"querying {target_bot}: {err_msg}"
                                ),
                            },
                        )
                    self._emit_village(
                        "scout.status_changed",
                        {"scout_id": scout_id, "consecutive_failures": fails, "status": "error"},
                    )
                return {
                    "run_id": run_id,
                    "scout_id": scout_id,
                    "status": "error",
                    "dry_run": dry_run,
                    "duration_ms": duration_ms,
                    "fetched_preview": "",
                    "diff_changed": False,
                    "notify_butler": False,
                    "butler_summary": "",
                    "memory_candidate": None,
                    "summary": f"Failed to query {target_bot}",
                    "error": err_msg,
                }
            finally:
                self._emit_village(
                    "edge.completed",
                    {"from_agent_id": scout_id, "to_agent_id": target_bot, "status": "ok"},
                )

            payload_hash = hashlib.sha256(fetched_text.encode("utf-8")).hexdigest()
            prev_hash = scout.get("last_payload_hash")
            diff_changed = payload_hash != prev_hash

            if bool(scout.get("diff_only", 1)) and not diff_changed and not dry_run:
                duration_ms = int((time.monotonic() - t0) * 1000)
                await update_scout(
                    auto_db,
                    scout_id,
                    last_run_at=started_at,
                    last_run_status="unchanged",
                    last_run_summary="No changes detected since last run.",
                    consecutive_failures=0,
                )
                await record_scout_run(
                    auto_db,
                    run_id=run_id,
                    scout_id=scout_id,
                    started_at=started_at,
                    duration_ms=duration_ms,
                    status="unchanged",
                    diff_changed=False,
                    butler_notified=False,
                    memory_submitted=False,
                    summary="No changes detected since last run.",
                )
                return {
                    "run_id": run_id,
                    "scout_id": scout_id,
                    "status": "unchanged",
                    "dry_run": False,
                    "duration_ms": duration_ms,
                    "fetched_preview": fetched_text[:600],
                    "diff_changed": False,
                    "notify_butler": False,
                    "butler_summary": "",
                    "memory_candidate": None,
                    "summary": "No changes detected since last run.",
                }

            user_prompt = (
                f"Scout Name: {scout['name']}\n"
                f"Target Integration Bot: {target_bot}\n"
                f"Scout Instructions:\n{prompt_md}\n\n"
                f"Fetched Data:\n{fetched_text[:4000]}"
            )
            raw_analysis = await self._invoke_llm(scout_id, _SCOUT_ANALYSIS_SYSTEM_PROMPT, user_prompt)
            parsed = _parse_analysis_json(raw_analysis)
            duration_ms = int((time.monotonic() - t0) * 1000)

            in_quiet = _in_quiet_hours(
                scout.get("quiet_hours_json"),
                timezone=str(scout.get("timezone") or "UTC"),
            )
            will_notify_butler = bool(parsed["notify_butler"]) and not in_quiet
            will_submit_memory = bool(parsed["memory_candidate"])

            if not dry_run:
                if will_notify_butler and self._event_bus is not None:
                    self._event_bus.publish(
                        "agent.alert",
                        publisher_id=scout_id,
                        payload={
                            "severity": "info",
                            "summary": parsed["butler_summary"] or parsed["summary"],
                        },
                    )
                    self._emit_village(
                        "edge.started",
                        {
                            "from_agent_id": scout_id,
                            "to_agent_id": "master",
                            "label": "Scout report",
                            "kind": "scout",
                        },
                    )
                    self._emit_village(
                        "edge.completed",
                        {"from_agent_id": scout_id, "to_agent_id": "master", "status": "ok"},
                    )

                if will_submit_memory and self._event_bus is not None:
                    self._event_bus.publish(
                        "scout.memory_candidate",
                        publisher_id="hub",
                        payload={
                            "scout_id": scout_id,
                            "scout_name": scout["name"],
                            "target_integration_bot_id": target_bot,
                            "text": parsed["memory_candidate"],
                            "user_id": scout.get("owner_user_id") or "usr_primary",
                        },
                    )

                await update_scout(
                    auto_db,
                    scout_id,
                    last_payload_hash=payload_hash,
                    last_run_at=started_at,
                    last_run_status="ok",
                    last_run_summary=parsed["summary"] or "Scout run completed.",
                    consecutive_failures=0,
                )
                await record_scout_run(
                    auto_db,
                    run_id=run_id,
                    scout_id=scout_id,
                    started_at=started_at,
                    duration_ms=duration_ms,
                    status="ok",
                    diff_changed=diff_changed,
                    butler_notified=will_notify_butler,
                    memory_submitted=will_submit_memory,
                    summary=parsed["summary"] or "Scout run completed.",
                )
                self._emit_village(
                    "scout.status_changed",
                    {"scout_id": scout_id, "consecutive_failures": 0, "status": "ok"},
                )

            return {
                "run_id": run_id,
                "scout_id": scout_id,
                "status": "dry_run" if dry_run else "ok",
                "dry_run": dry_run,
                "duration_ms": duration_ms,
                "fetched_preview": fetched_text[:600],
                "diff_changed": diff_changed,
                "quiet_hours_active": in_quiet,
                "notify_butler": will_notify_butler,
                "butler_summary": parsed["butler_summary"],
                "memory_candidate": parsed["memory_candidate"],
                "summary": parsed["summary"] or "Scout run completed.",
            }
