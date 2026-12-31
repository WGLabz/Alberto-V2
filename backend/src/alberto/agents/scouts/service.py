"""Hub-hosted ScoutService: autonomous first-class periodic integration scouts.

Flow:
  Cron (DeterministicScheduler) -> ScoutService.run_scout(scout_id)
    1. Wait for chat_idle_event (non-dry-run) so oMLX isn't contested
    2. Resolve target bot(s): pinned bot(s) OR Auto-selected from prompt over active roster
    3. Emit Village edge Scout -> Integration Bot(s) & query via Hub A2A (hub.ask_bot)
    4. Diff-check combined payload hash (skip LLM if diff_only & unchanged)
    5. Analyze via Scout's configured LLM (honoring BKL-05 thinking_mode) + anti-spam recent titles
    6. Publish rich briefing -> briefing-minion (HTML + Attention Hub + Mobile Push) & memory-agent
    7. Record run in scout_runs (capped at 20) & update consecutive_failures (3-strike alert)
"""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
import json
import re
import time
from collections.abc import Awaitable, Callable
from contextlib import nullcontext, suppress
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import SecretStr

from alberto.agents.bots.memory.scrubber import SecretScrubber
from alberto.agents.minions.briefing.service import markdown_to_safe_html
from alberto.core.bot_files import read_bot_prompt_files
from alberto.core.config import Settings
from alberto.core.ids import new_ulid
from alberto.core.logging import get_logger
from alberto.core.vault import CredentialVault
from alberto.models.domain.llm import LLMEndpointConfig
from alberto.stores.auth import get_user_by_id
from alberto.stores.automation import (
    get_scout,
    list_recent_attention_by_source,
    record_scout_run,
    update_scout,
)
from alberto.stores.control import append_activity_log
from alberto.stores.registry import (
    get_agent_runtime_config,
    get_llm_endpoint,
    list_agents,
    list_llm_endpoints,
)
from alberto.worker.model_factory import ModelFactory, enable_thinking_context

logger = get_logger(__name__)

LLMInvoker = Callable[[str, str], Awaitable[str]]
_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)
_run_telemetry: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "scout_run_telemetry", default=None
)


def _new_telemetry_bucket() -> dict[str, Any]:
    return {
        "llm_calls": 0,
        "llm_latency_ms": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "tokens_per_sec": 0.0,
        "model_name": None,
    }


def _record_llm_usage(
    *,
    latency_ms: int,
    resp: Any | None = None,
    model_name: str | None = None,
) -> None:
    bucket = _run_telemetry.get()
    if bucket is None:
        return
    bucket["llm_calls"] += 1
    bucket["llm_latency_ms"] += latency_ms
    if model_name:
        bucket["model_name"] = model_name
    if resp is None:
        return
    usage = getattr(resp, "usage_metadata", None) or {}
    if not usage:
        meta = getattr(resp, "response_metadata", None) or {}
        tu = meta.get("token_usage") or meta.get("usage") or {}
        usage = {
            "input_tokens": tu.get("prompt_tokens") or tu.get("input_tokens") or 0,
            "output_tokens": tu.get("completion_tokens") or tu.get("output_tokens") or 0,
            "total_tokens": tu.get("total_tokens") or 0,
        }
    in_tok = int(usage.get("input_tokens") or 0)
    out_tok = int(usage.get("output_tokens") or 0)
    tot_tok = int(usage.get("total_tokens") or (in_tok + out_tok))
    bucket["prompt_tokens"] += in_tok
    bucket["completion_tokens"] += out_tok
    bucket["total_tokens"] += tot_tok
    if bucket["llm_latency_ms"] > 0 and bucket["completion_tokens"] > 0:
        bucket["tokens_per_sec"] = round(
            bucket["completion_tokens"] / (bucket["llm_latency_ms"] / 1000.0), 1
        )

_SCOUT_PLANNER_SYSTEM_PROMPT = (
    "You are a fast Scout router choosing which connected specialist bots to query for a "
    "periodic Scout's mission. Output ONLY valid JSON matching:\n"
    '{"targets": [{"agent_id": "exact_id", "instruction": "concise query for this bot"}]}\n'
    "Rules:\n"
    "- Pick 1 to 3 exact agent_ids from the Available Specialists roster that match the mission.\n"
    "- Never invent agent_ids not in the roster.\n"
    "- Each instruction must be self-contained and specific to that specialist.\n"
    "Never include markdown fences or extra text."
)

_SCOUT_WORKING_STATE_MAX_CHARS = 1_500

_SCOUT_ANALYSIS_SYSTEM_PROMPT = (
    "You are an autonomous Alberto Scout analyzing fresh data fetched from the user's "
    "integrations. Follow the Scout's instructions carefully and output ONLY valid JSON matching:\n"
    '{"publish_attention": false, "title": "", "severity": "info", "summary": "", '
    '"details_md": "", "memory_candidate": null, "working_state_md": null}\n'
    "Rules:\n"
    "- publish_attention: true when there is an actionable briefing, important update, or alert "
    "matching the Scout's instructions (and NOT already covered in Recently Published Briefings "
    "unless something changed). For scheduled daily digests (e.g. morning briefings), ALWAYS set "
    "publish_attention: true with a concise summary even on calm days.\n"
    "- title: short crisp headline (<= 80 chars) when publish_attention is true.\n"
    "- severity: 'urgent' (immediate action/deadline/critical failure), 'warning' (needs "
    "attention soon), or 'info' (routine morning/scheduled briefing).\n"
    "- summary: concise 1-2 sentence mobile push preview (<= 220 chars).\n"
    "- details_md: rich, well-structured Markdown briefing preserving all exact dates, amounts, "
    "names, and items for the Attention Hub detail page.\n"
    "- memory_candidate: concise durable personal facts/entities/preferences worth remembering "
    "long-term, or null if only transient telemetry.\n"
    "- working_state_md: optional concise Markdown baseline/checklist (<= 1200 chars) for THIS "
    "Scout's next run (e.g. tracked baselines, pending checks, already-seen items), or null to "
    "keep existing working state unchanged.\n"
    "Never include markdown fences or extra text."
)

_SOUL_GEN_SYSTEM_PROMPT = (
    "You are Master Butler creating a soul.md personality file for a new non-chat Scout "
    "living in Scout Town of Alberto's 3D Cyber City. Output ONLY valid Markdown starting with "
    "YAML frontmatter delimited by --- lines containing:\n"
    "archetype, accent_color (hex #RRGGBB), chronotype (early_bird|day_walker|night_owl), "
    "sociability (0.0-1.0), commute_mode (walk|bike|scooter), "
    "home_style (archivist_cottage|minimal_pod), "
    "accessory (none|visor|shades|glasses|headphones|antenna), "
    "favorite_venues (list including scout_town and 2 other venues from: bistro, bakery, bookshop, "
    "night_market, arcade, zoo, bench, playground), "
    "idle_quips (3 short in-character lines <= 55 chars).\n"
    "After the closing ---, write a 2-3 sentence persona description "
    "matching the Scout's name and domain."
)


def _iso_utc(dt: datetime | None = None) -> str:
    return (dt or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _in_quiet_hours(
    quiet_hours_json: str | None, timezone: str = "UTC", now_utc: datetime | None = None
) -> bool:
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


def _parse_pinned_bot_ids(scout: dict[str, Any]) -> list[str]:
    """Return pinned specialist bot IDs from target_bot_ids_json + legacy target field."""
    out: list[str] = []
    raw_json = scout.get("target_bot_ids_json")
    if raw_json:
        with suppress(Exception):
            arr = json.loads(str(raw_json))
            if isinstance(arr, list):
                for item in arr:
                    s = str(item or "").strip()
                    if s and s not in out:
                        out.append(s)
    legacy = str(scout.get("target_integration_bot_id") or "").strip()
    if legacy and legacy != "auto" and legacy not in out:
        out.append(legacy)
    return out


def _parse_analysis_json(raw: str, *, fallback_title: str = "Scout Briefing") -> dict[str, Any]:
    text = raw.strip()
    m = _JSON_BLOCK_RE.search(text)
    if m:
        text = m.group(0)
    with suppress(Exception):
        data = json.loads(text)
        if isinstance(data, dict):
            # Support both new publish_attention schema and legacy notify_butler schema
            publish = bool(data.get("publish_attention", data.get("notify_butler", False)))
            sev = str(data.get("severity") or "info").strip().lower()
            if sev not in ("info", "warning", "urgent"):
                sev = "info"
            summary = str(data.get("summary") or data.get("butler_summary") or "").strip()[:240]
            butler_summary = str(data.get("butler_summary") or summary).strip()[:240]
            details_md = str(data.get("details_md") or butler_summary or summary).strip()
            title = str(data.get("title") or fallback_title).strip()[:120]
            return {
                "parse_ok": True,
                "publish_attention": publish,
                "notify_butler": publish,
                "title": title,
                "severity": sev,
                "butler_summary": butler_summary,
                "details_md": details_md,
                "memory_candidate": (
                    str(data.get("memory_candidate")).strip()
                    if data.get("memory_candidate")
                    else None
                ),
                "working_state_md": (
                    str(data.get("working_state_md")).strip()[:_SCOUT_WORKING_STATE_MAX_CHARS]
                    if data.get("working_state_md") is not None
                    else None
                ),
                "summary": summary[:180],
            }
    fallback = raw.strip()[:180] or "Scout analysis completed."
    return {
        "parse_ok": False,
        "publish_attention": False,
        "notify_butler": False,
        "title": fallback_title,
        "severity": "info",
        "butler_summary": "",
        "details_md": "",
        "memory_candidate": None,
        "working_state_md": None,
        "summary": fallback,
    }


def _resolve_thinking_flags(thinking_mode: str | None) -> tuple[bool, bool]:
    """Map BKL-05 thinking_mode -> (bot_enable_thinking, analysis_enable_thinking)."""
    mode = (thinking_mode or "fast").strip().lower()
    if mode == "deep":
        return True, True
    if mode == "butler":
        return False, True
    return False, False


class ScoutService:
    """Hub-hosted runner for autonomous non-chat periodic Scouts."""

    def __init__(
        self,
        settings: Settings,
        *,
        hub: Any,
        event_bus: Any | None = None,
        village_bus: Any | None = None,
        chat_idle_event: asyncio.Event | None = None,
        llm_invoker: LLMInvoker | None = None,
        briefing_minion: Any | None = None,
        retrieval: Any | None = None,
        auth: Any | None = None,
    ) -> None:
        self._cfg = settings
        self._hub = hub
        self._event_bus = event_bus
        self._village_bus = village_bus
        self._chat_idle_event = chat_idle_event
        self._llm_invoker = llm_invoker
        self._briefing_minion = briefing_minion
        self._retrieval = retrieval
        self._auth = auth
        self._run_locks: dict[str, asyncio.Lock] = {}

    def _lock_for(self, scout_id: str) -> asyncio.Lock:
        lock = self._run_locks.get(scout_id)
        if lock is None:
            lock = asyncio.Lock()
            self._run_locks[scout_id] = lock
        return lock

    async def _invoke_llm(
        self,
        scout_id: str,
        system_prompt: str,
        user_prompt: str,
        *,
        enable_thinking: bool = False,
    ) -> str:
        if self._llm_invoker is not None:
            t_llm = time.monotonic()
            with enable_thinking_context(enable_thinking):
                out = await self._llm_invoker(system_prompt, user_prompt)
            _record_llm_usage(latency_ms=int((time.monotonic() - t_llm) * 1000))
            return out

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
            model_name=model_name
            or str(ep_row.get("default_model") or self._cfg.default_llm_model),
            base_url=str(ep_row["base_url"]) if ep_row.get("base_url") else None,
            api_key=api_key,
            read_timeout_sec=600.0,
            model_params={"temperature": 0.2},
        )
        model = ModelFactory.build_chat_model(ep)
        t_llm = time.monotonic()
        with enable_thinking_context(enable_thinking):
            resp = await model.ainvoke(
                [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
            )
        _record_llm_usage(
            latency_ms=int((time.monotonic() - t_llm) * 1000),
            resp=resp,
            model_name=ep.model_name,
        )
        return str(getattr(resp, "content", resp) or "")

    async def generate_soul_with_butler(
        self,
        *,
        name: str,
        target_integration_bot_id: str,
        prompt: str = "",
    ) -> str:
        """Draft a unique soul.md for a Scout using Master's configured LLM (thinking OFF)."""
        target_desc = target_integration_bot_id or "Auto-selected specialist bots"
        instruction = (
            f"Draft a soul.md personality file for a new Alberto Scout named '{name}'.\n"
            f"Target integration bot: {target_desc}\n"
            f"Scout mission prompt: {prompt or 'Periodic monitoring and syncing.'}\n"
            "Return ONLY the raw soul.md content starting with --- frontmatter."
        )
        raw = await self._invoke_llm(
            "master", _SOUL_GEN_SYSTEM_PROMPT, instruction, enable_thinking=False
        )
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```[a-zA-Z]*\n?", "", cleaned)
            cleaned = re.sub(r"\n?```$", "", cleaned).strip()
        return cleaned

    def _emit_village(self, event_type: str, payload: dict[str, Any]) -> None:
        if self._village_bus is not None:
            with suppress(Exception):
                self._village_bus.publish(event_type, payload)

    async def _log_audit(
        self,
        *,
        run_id: str,
        scout_id: str,
        to_agent_id: str,
        event_type: str,
        summary: str,
        duration_ms: int,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        audit_db = self._cfg.control_db_path("audit_logs")
        if not audit_db.is_file():
            return
        try:
            await append_activity_log(
                audit_db,
                request_id=run_id,
                from_agent_id=scout_id,
                to_agent_id=to_agent_id,
                event_type=event_type,
                summary=summary[:400],
                metadata=metadata,
                duration_ms=duration_ms,
                source="scout",
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("scout_audit_log_failed", scout_id=scout_id, error=type(exc).__name__)

    async def _list_eligible_specialists(self) -> list[dict[str, Any]]:
        """List active specialist bots eligible for Scout auto-routing."""
        rows = await list_agents(self._cfg, include_helpers=False)
        return [
            r
            for r in rows
            if r.get("lifecycle_status") == "active"
            and r.get("role") != "master"
            and r.get("id") not in ("master", "memory-agent", "soul-agent")
            and r.get("category") not in ("minion", "scout", "soul_planner", "helper")
        ]

    async def _build_user_context(self, user_id: str | None) -> str:
        """Build a `[Speaker: ...]` context header for the Scout's owner/runner user."""
        uid = (user_id or "usr_primary").strip() or "usr_primary"
        auth_db = self._cfg.control_db_path("auth")
        if not auth_db.is_file():
            return ""
        try:
            user = await get_user_by_id(auth_db, uid)
        except Exception as exc:  # noqa: BLE001
            logger.warning("scout_user_context_failed", user_id=uid, error=type(exc).__name__)
            return ""
        if not user:
            return ""
        display_name = str(user.get("display_name") or user.get("username") or uid)
        role = str(user.get("role") or "adult")
        lines = [f"[Speaker: {display_name} (user_id={uid}, role={role})]"]
        if user.get("relationship_label"):
            lines.append(f"Role in family: {user['relationship_label']}")
        if user.get("email"):
            lines.append(f"Email: {user['email']}")
        return "\n".join(lines)

    async def _resolve_target_plan(
        self,
        scout: dict[str, Any],
        *,
        fetch_prompt: str,
        prompt_md: str,
        user_context: str = "",
    ) -> list[tuple[str, str]]:
        """Return list of `(bot_id, instruction)` pairs — pinned or auto-selected from prompt."""
        pinned = _parse_pinned_bot_ids(scout)
        if pinned:
            return [(bid, fetch_prompt) for bid in pinned]

        eligible = await self._list_eligible_specialists()
        if not eligible:
            raise RuntimeError("No active specialist bots available for Auto Scout routing.")
        if len(eligible) == 1:
            return [(str(eligible[0]["id"]), fetch_prompt)]

        roster_lines = [
            f"- {r['id']} | {r.get('name', r['id'])} "
            f"({r.get('category', 'utility')}) — {r.get('summary', '')}"
            for r in eligible
        ]
        planner_user = (
            (f"{user_context}\n\n" if user_context else "")
            + f"Scout Name: {scout['name']}\n"
            f"Fetch Prompt: {fetch_prompt}\n"
            f"Analysis Instructions: {prompt_md[:800]}\n\n"
            "Available Specialists:\n" + "\n".join(roster_lines)
        )
        valid_ids = {str(r["id"]) for r in eligible}
        try:
            raw = await self._invoke_llm(
                str(scout["id"]),
                _SCOUT_PLANNER_SYSTEM_PROMPT,
                planner_user,
                enable_thinking=False,
            )
            text = raw.strip()
            m = _JSON_BLOCK_RE.search(text)
            if m:
                text = m.group(0)
            parsed = json.loads(text)
            targets = parsed.get("targets") if isinstance(parsed, dict) else None
            plan: list[tuple[str, str]] = []
            seen: set[str] = set()
            if isinstance(targets, list):
                for item in targets[:3]:
                    if not isinstance(item, dict):
                        continue
                    aid = str(item.get("agent_id") or "").strip()
                    instr = str(item.get("instruction") or fetch_prompt).strip()
                    if aid in valid_ids and aid not in seen:
                        seen.add(aid)
                        plan.append((aid, instr))
            if plan:
                return plan
        except Exception as exc:  # noqa: BLE001
            logger.warning("scout_auto_route_fallback", scout_id=scout["id"], error=str(exc))

        # Deterministic keyword match fallback if planner LLM didn't return valid JSON
        haystack = f"{scout['name']} {fetch_prompt} {prompt_md}".lower()
        scored: list[tuple[int, str]] = []
        for r in eligible:
            rid = str(r["id"])
            tokens = (
                f"{rid} {r.get('name', '')} {r.get('category', '')} {r.get('summary', '')}".lower()
            )
            score = sum(1 for w in re.findall(r"[a-z]{3,}", haystack) if w in tokens)
            if score > 0:
                scored.append((score, rid))
        scored.sort(reverse=True)
        if scored:
            return [(rid, fetch_prompt) for _, rid in scored[:2]]
        return [(str(eligible[0]["id"]), fetch_prompt)]

    async def run_scout(
        self,
        scout_id: str,
        *,
        dry_run: bool = False,
        run_as_user_id: str | None = None,
    ) -> dict[str, Any]:
        """Execute a Scout run (or dry-run test) against pinned or auto-selected bot(s)."""
        auto_db = self._cfg.control_db_path("automation")
        scout = await get_scout(auto_db, scout_id)
        if scout is None:
            raise ValueError(f"Scout not found: {scout_id}")

        lock_cm: Any = nullcontext() if dry_run else self._lock_for(scout_id)
        async with lock_cm:
            if not dry_run and self._chat_idle_event is not None:
                await self._chat_idle_event.wait()

            t0 = time.monotonic()
            started_at = _iso_utc()
            run_id = new_ulid("srn")
            tel_bucket = _new_telemetry_bucket()
            _run_telemetry.set(tel_bucket)
            steps: list[dict[str, Any]] = []
            fetch_prompt = str(scout.get("fetch_prompt") or "").strip() or (
                "Provide a concise current status and inventory summary."
            )
            bot_files = read_bot_prompt_files(scout_id, settings=self._cfg)
            prompt_md = str(bot_files.get("prompt_md") or "")
            thinking_mode = str(scout.get("thinking_mode") or "fast")
            bot_think, analysis_think = _resolve_thinking_flags(thinking_mode)
            effective_user_id = (
                (run_as_user_id or "").strip()
                or str(scout.get("owner_user_id") or "").strip()
                or "usr_primary"
            )
            user_context = await self._build_user_context(effective_user_id)

            t_route = time.monotonic()
            try:
                target_plan = await self._resolve_target_plan(
                    scout,
                    fetch_prompt=fetch_prompt,
                    prompt_md=prompt_md,
                    user_context=user_context,
                )
            except Exception as exc:  # noqa: BLE001
                steps.append(
                    {
                        "name": "route",
                        "status": "error",
                        "duration_ms": int((time.monotonic() - t_route) * 1000),
                        "detail": str(exc)[:200],
                    }
                )
                duration_ms = int((time.monotonic() - t0) * 1000)
                return await self._handle_fetch_error(
                    auto_db=auto_db,
                    scout=scout,
                    scout_id=scout_id,
                    run_id=run_id,
                    started_at=started_at,
                    duration_ms=duration_ms,
                    target_label="auto-router",
                    err_msg=str(exc)[:300],
                    dry_run=dry_run,
                    steps=steps,
                )

            queried_bots = [bid for bid, _ in target_plan]
            steps.append(
                {
                    "name": "route",
                    "status": "ok",
                    "duration_ms": int((time.monotonic() - t_route) * 1000),
                    "detail": f"Targets: {', '.join(queried_bots)}",
                }
            )

            async def _query_one(idx: int, target_bot: str, instruction: str) -> tuple[str, str]:
                self._emit_village(
                    "edge.started",
                    {
                        "from_agent_id": scout_id,
                        "to_agent_id": target_bot,
                        "label": f"Scout: {scout['name']}",
                        "kind": "scout",
                    },
                )
                status = "ok"
                t_bot = time.monotonic()
                try:
                    bot_instruction = (
                        f"{user_context}\n\n{instruction}" if user_context else instruction
                    )
                    bot_res = await self._hub.ask_bot(
                        target_agent_id=target_bot,
                        instruction=bot_instruction,
                        caller_agent_id="master",
                        caller_role="master",
                        hop_count=0,
                        context_id=f"scout_{scout_id}_{run_id}_{idx}",
                        enable_thinking=bot_think,
                        timeout_sec=600.0,
                    )
                    reply = str(bot_res.get("reply") or "").strip()
                    steps.append(
                        {
                            "name": f"fetch:{target_bot}",
                            "status": "ok",
                            "duration_ms": int((time.monotonic() - t_bot) * 1000),
                            "detail": f"{len(reply)} chars",
                        }
                    )
                    return target_bot, reply
                except Exception as exc:
                    status = "error"
                    steps.append(
                        {
                            "name": f"fetch:{target_bot}",
                            "status": "error",
                            "duration_ms": int((time.monotonic() - t_bot) * 1000),
                            "detail": str(exc)[:200],
                        }
                    )
                    raise
                finally:
                    self._emit_village(
                        "edge.completed",
                        {"from_agent_id": scout_id, "to_agent_id": target_bot, "status": status},
                    )

            try:
                # Query bots sequentially so single-GPU local oMLX doesn't thrash KV cache
                results = [
                    await _query_one(i, bid, instr) for i, (bid, instr) in enumerate(target_plan)
                ]
                if len(results) == 1:
                    fetched_text = results[0][1]
                else:
                    fetched_text = "\n\n".join(f"### {bid}\n{txt}" for bid, txt in results)
            except Exception as exc:  # noqa: BLE001
                duration_ms = int((time.monotonic() - t0) * 1000)
                return await self._handle_fetch_error(
                    auto_db=auto_db,
                    scout=scout,
                    scout_id=scout_id,
                    run_id=run_id,
                    started_at=started_at,
                    duration_ms=duration_ms,
                    target_label=", ".join(queried_bots),
                    err_msg=str(exc)[:300],
                    dry_run=dry_run,
                    steps=steps,
                )

            payload_hash = hashlib.sha256(fetched_text.encode("utf-8")).hexdigest()
            prev_hash = scout.get("last_payload_hash")
            diff_changed = payload_hash != prev_hash
            steps.append(
                {
                    "name": "diff",
                    "status": "ok" if diff_changed else "skipped",
                    "duration_ms": 0,
                    "detail": (
                        f"changed ({payload_hash[:8]})"
                        if diff_changed
                        else f"unchanged ({payload_hash[:8]})"
                    ),
                }
            )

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
                await self._log_audit(
                    run_id=run_id,
                    scout_id=scout_id,
                    to_agent_id=",".join(queried_bots) or "auto",
                    event_type="scout.run_completed",
                    summary=f"{scout['name']}: unchanged (diff-only skip)",
                    duration_ms=duration_ms,
                    metadata={
                        "status": "unchanged",
                        "queried_bots": queried_bots,
                        "diff_changed": False,
                        "thinking_mode": thinking_mode,
                        "telemetry": dict(tel_bucket),
                        "steps": steps,
                    },
                )
                logger.info(
                    "scout_run_timing",
                    scout_id=scout_id,
                    status="unchanged",
                    total_ms=duration_ms,
                    llm_calls=tel_bucket["llm_calls"],
                    llm_ms=tel_bucket["llm_latency_ms"],
                    total_tokens=tel_bucket["total_tokens"],
                )
                return {
                    "run_id": run_id,
                    "scout_id": scout_id,
                    "status": "unchanged",
                    "dry_run": False,
                    "duration_ms": duration_ms,
                    "queried_bots": queried_bots,
                    "fetched_preview": fetched_text[:600],
                    "diff_changed": False,
                    "notify_butler": False,
                    "publish_attention": False,
                    "telemetry": dict(tel_bucket),
                    "steps": steps,
                    "butler_summary": "",
                    "details_md": "",
                    "details_html": "",
                    "memory_candidate": None,
                    "summary": "No changes detected since last run.",
                }

            # Anti-spam dedup: include last 3 published Attention titles/summaries
            recent_items = await list_recent_attention_by_source(auto_db, scout_id, limit=3)
            recent_block = ""
            if recent_items:
                lines = [
                    f"- [{r.get('severity', 'info')}] {r.get('title', '')}: {r.get('summary', '')}"
                    for r in recent_items
                ]
                recent_block = (
                    "\n\n[Recently Published Briefings — Do NOT repeat unchanged items]\n"
                    + "\n".join(lines)
                )

            memory_block = ""
            if self._retrieval is not None:
                t_mem = time.monotonic()
                try:
                    from alberto.agents.bots.memory import scope_token_for_user
                    from alberto.harvest.recall_format import format_memory_context
                    from alberto.stores.harvest import list_stale_agent_ids

                    owner_uid = str(scout.get("owner_user_id") or "usr_primary")
                    owner_role = "owner" if owner_uid == "usr_primary" else "adult"
                    all_uids = [owner_uid]
                    if self._auth is not None and hasattr(self._auth, "list_users"):
                        users = await self._auth.list_users()
                        for u in users:
                            if str(u.id) == owner_uid:
                                owner_role = str(getattr(u, "role", owner_role) or owner_role)
                        if owner_role in ("owner", "adult"):
                            all_uids = [str(u.id) for u in users]
                    mem_tok = scope_token_for_user(
                        owner_uid,
                        role=owner_role,
                        caller_agent_id=scout_id,
                        all_user_ids=all_uids,
                    )
                    recall_q = f"{scout['name']} {prompt_md[:400]} {fetched_text[:400]}"
                    mem_res = await self._retrieval.retrieve(
                        mem_tok,
                        query=recall_q,
                        max_tokens=400,
                        min_vector_score=0.52,
                    )
                    hits = mem_res.get("items") or mem_res.get("results") or []
                    stale_sources = await list_stale_agent_ids(
                        self._cfg.control_db_path("automation")
                    )
                    mem_lines, _ = format_memory_context(
                        hits,
                        graph=getattr(self._retrieval, "_graph", None),
                        stale_sources=stale_sources,
                        max_tokens=400,
                    )
                    if mem_lines:
                        memory_block = "\n\n[Relevant Memory Context]\n" + "\n".join(mem_lines)
                    steps.append(
                        {
                            "name": "memory_recall",
                            "status": "ok",
                            "duration_ms": int((time.monotonic() - t_mem) * 1000),
                            "detail": f"{len(mem_lines)} context line(s)",
                        }
                    )
                except Exception as exc:  # noqa: BLE001
                    steps.append(
                        {
                            "name": "memory_recall",
                            "status": "skipped",
                            "duration_ms": int((time.monotonic() - t_mem) * 1000),
                            "detail": type(exc).__name__,
                        }
                    )

            existing_working_state = str(scout.get("working_state_md") or "").strip()[
                :_SCOUT_WORKING_STATE_MAX_CHARS
            ]
            working_state_block = (
                f"\n\n[Scout Working State]\n{existing_working_state}"
                if existing_working_state
                else ""
            )
            user_prompt = (
                (f"{user_context}\n\n" if user_context else "")
                + f"Scout Name: {scout['name']}\n"
                f"Queried Bot(s): {', '.join(queried_bots)}\n"
                f"Scout Instructions:\n{prompt_md}"
                f"{recent_block}"
                f"{working_state_block}"
                f"{memory_block}\n\n"
                f"Fetched Data:\n{fetched_text[:5000]}"
            )
            t_analyze = time.monotonic()
            try:
                raw_analysis = await self._invoke_llm(
                    scout_id,
                    _SCOUT_ANALYSIS_SYSTEM_PROMPT,
                    user_prompt,
                    enable_thinking=analysis_think,
                )
            except Exception as exc:  # noqa: BLE001
                err_msg = f"{type(exc).__name__}: {str(exc)[:260]}"
                steps.append(
                    {
                        "name": "analyze",
                        "status": "error",
                        "duration_ms": int((time.monotonic() - t_analyze) * 1000),
                        "detail": err_msg[:200],
                    }
                )
                duration_ms = int((time.monotonic() - t0) * 1000)
                return await self._handle_fetch_error(
                    auto_db=auto_db,
                    scout=scout,
                    scout_id=scout_id,
                    run_id=run_id,
                    started_at=started_at,
                    duration_ms=duration_ms,
                    target_label="llm-analysis",
                    err_msg=err_msg,
                    dry_run=dry_run,
                    steps=steps,
                )
            parsed = _parse_analysis_json(raw_analysis, fallback_title=str(scout["name"]))
            if not parsed.get("parse_ok", True):
                retry_prompt = (
                    f"{user_prompt}\n\n"
                    "IMPORTANT: Your previous response was truncated or invalid JSON. "
                    "Return ONLY a single complete, valid JSON object with keys "
                    "publish_attention, title, severity, summary, details_md, memory_candidate. "
                    "Keep details_md concise so the JSON is not truncated."
                )
                with suppress(Exception):
                    retry_raw = await self._invoke_llm(
                        scout_id,
                        _SCOUT_ANALYSIS_SYSTEM_PROMPT,
                        retry_prompt,
                        enable_thinking=False,
                    )
                    parsed = _parse_analysis_json(retry_raw, fallback_title=str(scout["name"]))
                if not parsed.get("parse_ok", True):
                    err_msg = f"Invalid or truncated JSON from analysis LLM: {parsed['summary'][:160]}"
                    steps.append(
                        {
                            "name": "analyze",
                            "status": "error",
                            "duration_ms": int((time.monotonic() - t_analyze) * 1000),
                            "detail": err_msg[:200],
                        }
                    )
                    duration_ms = int((time.monotonic() - t0) * 1000)
                    return await self._handle_fetch_error(
                        auto_db=auto_db,
                        scout=scout,
                        scout_id=scout_id,
                        run_id=run_id,
                        started_at=started_at,
                        duration_ms=duration_ms,
                        target_label="llm-analysis-json",
                        err_msg=err_msg,
                        dry_run=dry_run,
                        steps=steps,
                    )
            duration_ms = int((time.monotonic() - t0) * 1000)
            steps.append(
                {
                    "name": "analyze",
                    "status": "ok",
                    "duration_ms": int((time.monotonic() - t_analyze) * 1000),
                    "detail": (parsed["summary"] or "Completed")[:140],
                }
            )

            in_quiet = _in_quiet_hours(
                scout.get("quiet_hours_json"),
                timezone=str(scout.get("timezone") or "UTC"),
            )
            severity = str(parsed["severity"])
            will_publish = bool(parsed["publish_attention"])
            # Quiet Hours = Silent Save to Attention Hub; only suppress push unless urgent
            suppress_push = in_quiet and severity != "urgent"
            will_submit_memory = bool(parsed["memory_candidate"])

            details_html = ""
            if dry_run and will_publish:
                if self._briefing_minion is not None:
                    details_html, _ = await self._briefing_minion.format_briefing_html(
                        title=parsed["title"],
                        summary=parsed["summary"] or parsed["butler_summary"],
                        details_md=parsed["details_md"],
                        severity=severity,
                        source_name=str(scout["name"]),
                        caller_agent_id=scout_id,
                    )
                else:
                    details_html = markdown_to_safe_html(
                        parsed["title"],
                        parsed["summary"] or parsed["butler_summary"],
                        parsed["details_md"],
                    )

            if not dry_run:
                if will_publish and self._event_bus is not None:
                    self._event_bus.publish(
                        "agent.alert",
                        publisher_id=scout_id,
                        payload={
                            "source_type": "scout",
                            "source_name": str(scout["name"]),
                            "title": parsed["title"],
                            "severity": severity,
                            "summary": parsed["butler_summary"] or parsed["summary"],
                            "details_md": parsed["details_md"],
                            "owner_user_id": scout.get("owner_user_id") or "usr_primary",
                            "visibility": str(scout.get("visibility") or "shared"),
                            "suppress_push": suppress_push,
                            "metadata": {
                                "queried_bots": queried_bots,
                                "run_id": run_id,
                                "thinking_mode": thinking_mode,
                            },
                        },
                    )

                if will_submit_memory and self._event_bus is not None:
                    self._event_bus.publish(
                        "scout.memory_candidate",
                        publisher_id="hub",
                        payload={
                            "scout_id": scout_id,
                            "scout_name": scout["name"],
                            "target_integration_bot_id": ", ".join(queried_bots),
                            "text": parsed["memory_candidate"],
                            "user_id": scout.get("owner_user_id") or "usr_primary",
                        },
                    )

                new_working_state: str | None = None
                raw_ws = parsed.get("working_state_md")
                if raw_ws is not None:
                    scrubbed_ws = SecretScrubber().scrub(str(raw_ws)).scrubbed_text.strip()[
                        :_SCOUT_WORKING_STATE_MAX_CHARS
                    ]
                    if scrubbed_ws != existing_working_state:
                        new_working_state = scrubbed_ws

                await update_scout(
                    auto_db,
                    scout_id,
                    last_payload_hash=payload_hash,
                    last_run_at=started_at,
                    last_run_status="ok",
                    last_run_summary=parsed["summary"] or "Scout run completed.",
                    consecutive_failures=0,
                    working_state_md=new_working_state,
                )
                await record_scout_run(
                    auto_db,
                    run_id=run_id,
                    scout_id=scout_id,
                    started_at=started_at,
                    duration_ms=duration_ms,
                    status="ok",
                    diff_changed=diff_changed,
                    butler_notified=will_publish,
                    memory_submitted=will_submit_memory,
                    summary=parsed["summary"] or "Scout run completed.",
                )
                steps.append(
                    {
                        "name": "alert",
                        "status": "ok" if will_publish else "skipped",
                        "duration_ms": 0,
                        "detail": (
                            f"{severity} ({'quiet/muted' if suppress_push else 'notify'})"
                            if will_publish
                            else "no alert published"
                        ),
                    }
                )
                steps.append(
                    {
                        "name": "memory",
                        "status": "ok" if will_submit_memory else "skipped",
                        "duration_ms": 0,
                        "detail": "submitted" if will_submit_memory else "none",
                    }
                )
                await self._log_audit(
                    run_id=run_id,
                    scout_id=scout_id,
                    to_agent_id=",".join(queried_bots) or "auto",
                    event_type="scout.run_completed",
                    summary=parsed["summary"] or f"{scout['name']} run completed.",
                    duration_ms=duration_ms,
                    metadata={
                        "status": "ok",
                        "queried_bots": queried_bots,
                        "diff_changed": diff_changed,
                        "butler_notified": will_publish,
                        "memory_submitted": will_submit_memory,
                        "thinking_mode": thinking_mode,
                        "telemetry": dict(tel_bucket),
                        "steps": steps,
                    },
                )
                self._emit_village(
                    "scout.status_changed",
                    {"scout_id": scout_id, "consecutive_failures": 0, "status": "ok"},
                )

            logger.info(
                "scout_run_timing",
                scout_id=scout_id,
                status="dry_run" if dry_run else "ok",
                total_ms=duration_ms,
                llm_calls=tel_bucket["llm_calls"],
                llm_ms=tel_bucket["llm_latency_ms"],
                total_tokens=tel_bucket["total_tokens"],
                tokens_per_sec=tel_bucket["tokens_per_sec"],
            )
            return {
                "run_id": run_id,
                "scout_id": scout_id,
                "status": "dry_run" if dry_run else "ok",
                "dry_run": dry_run,
                "duration_ms": duration_ms,
                "queried_bots": queried_bots,
                "thinking_mode": thinking_mode,
                "fetched_preview": fetched_text[:600],
                "diff_changed": diff_changed,
                "quiet_hours_active": in_quiet,
                "suppress_push": suppress_push,
                "notify_butler": will_publish and not suppress_push,
                "publish_attention": will_publish,
                "title": parsed["title"],
                "severity": severity,
                "butler_summary": parsed["butler_summary"],
                "details_md": parsed["details_md"],
                "details_html": details_html,
                "memory_candidate": parsed["memory_candidate"],
                "summary": parsed["summary"] or "Scout run completed.",
                "telemetry": dict(tel_bucket),
                "steps": steps,
            }

    async def _handle_fetch_error(
        self,
        *,
        auto_db: Any,
        scout: dict[str, Any],
        scout_id: str,
        run_id: str,
        started_at: str,
        duration_ms: int,
        target_label: str,
        err_msg: str,
        dry_run: bool,
        steps: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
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
                summary=f"Failed to query {target_label}",
                error=err_msg,
            )
            if fails == 3 and self._event_bus is not None:
                self._event_bus.publish(
                    "agent.alert",
                    publisher_id=scout_id,
                    payload={
                        "source_type": "scout",
                        "source_name": str(scout["name"]),
                        "title": f"Scout failed 3x: {scout['name']}",
                        "severity": "warning",
                        "summary": (
                            f"Scout '{scout['name']}' failed 3 times in a row "
                            f"querying {target_label}: {err_msg}"
                        ),
                        "details_md": (
                            f"Scout **{scout['name']}** failed 3 consecutive runs querying "
                            f"`{target_label}`.\n\n**Error:** `{err_msg}`"
                        ),
                        "owner_user_id": scout.get("owner_user_id") or "usr_primary",
                        "visibility": str(scout.get("visibility") or "shared"),
                    },
                )
            await self._log_audit(
                run_id=run_id,
                scout_id=scout_id,
                to_agent_id=target_label,
                event_type="scout.run_failed",
                summary=f"{scout['name']} failed: {err_msg}",
                duration_ms=duration_ms,
                metadata={
                    "status": "error",
                    "target_label": target_label,
                    "consecutive_failures": fails,
                    "error": err_msg,
                    "telemetry": dict(_run_telemetry.get() or {}),
                    "steps": steps or [],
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
            "queried_bots": [],
            "fetched_preview": "",
            "diff_changed": False,
            "notify_butler": False,
            "publish_attention": False,
            "butler_summary": "",
            "details_md": "",
            "details_html": "",
            "memory_candidate": None,
            "summary": f"Failed to query {target_label}",
            "error": err_msg,
            "telemetry": dict(_run_telemetry.get() or {}),
            "steps": steps or [],
        }
