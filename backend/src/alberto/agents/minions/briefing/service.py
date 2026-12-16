"""Hub-hosted OOB Briefing Minion: HTML formatter, Attention Hub publisher & Scout analyzer."""

from __future__ import annotations

import html
import json
import re
import time
from collections.abc import Callable
from contextlib import suppress
from html.parser import HTMLParser
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import SecretStr

from alberto.core.bot_files import read_bot_prompt_files
from alberto.core.config import Settings
from alberto.core.ids import new_ulid
from alberto.core.logging import get_logger
from alberto.core.vault import CredentialVault
from alberto.models.domain.llm import LLMEndpointConfig, LLMProviderType
from alberto.stores.automation import (
    count_unread_attention,
    insert_attention_item,
    prune_old_attention_items,
)
from alberto.stores.registry import fetch_agent_boot_records
from alberto.worker.model_factory import ModelFactory, enable_thinking_context

logger = get_logger(__name__)

BRIEFING_MINION_ID = "briefing-minion"

_ALLOWED_TAGS = frozenset(
    {
        "section",
        "div",
        "article",
        "header",
        "h1",
        "h2",
        "h3",
        "h4",
        "p",
        "ul",
        "ol",
        "li",
        "table",
        "thead",
        "tbody",
        "tr",
        "th",
        "td",
        "strong",
        "b",
        "em",
        "i",
        "code",
        "pre",
        "span",
        "small",
        "hr",
        "br",
        "blockquote",
        "a",
    }
)
_VOID_TAGS = frozenset({"hr", "br"})
_DROP_CONTENT_TAGS = frozenset(
    {
        "script",
        "style",
        "iframe",
        "object",
        "embed",
        "form",
        "input",
        "button",
        "textarea",
        "svg",
        "math",
    }
)
_SAFE_CLASS_RE = re.compile(r"^[a-zA-Z0-9_\- ]{1,120}$")
_SAFE_HREF_RE = re.compile(r"^(https?://|mailto:)", re.IGNORECASE)
_FENCE_RE = re.compile(r"^```[a-zA-Z0-9_-]*\s*\n?|\n?```\s*$")
_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)

_ANALYZE_PROMPT_SYSTEM = (
    "You are Alberto's Briefing Minion auditing a user's Scout configuration against their "
    "connected specialist bots. Output ONLY valid JSON matching:\n"
    '{"status": "good|needs_changes", "matched_bots": ["agent_id"], '
    '"missing_capabilities": ["..."], "warnings": ["..."], '
    '"suggested_fetch_prompt": "...", "suggested_analysis_prompt": "...", '
    '"recommended_thinking_mode": "fast|butler|deep"}\n'
    "Rules:\n"
    "- matched_bots: exact agent_ids from the provided roster "
    "that can fulfill the Scout's mission.\n"
    "- missing_capabilities: capabilities the user asked for "
    "that NO active bot in the roster provides.\n"
    "- warnings: concise actionable issues (missing bot, vague alert criteria, "
    "high-frequency cron with deep thinking, etc.).\n"
    "- suggested_fetch_prompt: crisp, specific data-gathering instruction "
    "(preserve user intent).\n"
    "- suggested_analysis_prompt: clear criteria for what counts as "
    "urgent/warning/info and what to ignore.\n"
    "- recommended_thinking_mode: 'fast' for routine checks/status/weather/calendar, "
    "'butler' for complex digest synthesis, 'deep' only for heavy multi-step reasoning.\n"
    "- Set status='good' only when matched_bots is non-empty "
    "(or pinned bots exist) and there are no major warnings.\n"
    "Never include markdown fences or extra text."
)


class _AllowlistHTMLSanitizer(HTMLParser):
    """Strict allowlist HTML sanitizer: strips scripts, styles, iframes, handlers, unsafe URLs."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self._out: list[str] = []
        self._drop_depth = 0
        self._open_stack: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        low = tag.lower()
        if low in _DROP_CONTENT_TAGS:
            self._drop_depth += 1
            return
        if self._drop_depth > 0 or low not in _ALLOWED_TAGS:
            return

        safe_attrs: list[str] = []
        has_href = False
        for k, v in attrs:
            if not k or v is None:
                continue
            kl = k.lower().strip()
            if kl.startswith("on") or kl == "style":
                continue
            if kl == "class":
                cleaned = " ".join(v.split())
                if _SAFE_CLASS_RE.match(cleaned):
                    safe_attrs.append(f'class="{html.escape(cleaned, quote=True)}"')
            elif kl == "href" and low == "a":
                val = v.strip()
                if _SAFE_HREF_RE.match(val):
                    safe_attrs.append(f'href="{html.escape(val, quote=True)}"')
                    has_href = True
            elif kl in ("colspan", "rowspan") and low in ("td", "th"):
                if v.strip().isdigit():
                    safe_attrs.append(f'{kl}="{v.strip()}"')
        if low == "a" and has_href:
            safe_attrs.append('rel="noopener noreferrer"')
            safe_attrs.append('target="_blank"')

        attr_str = f" {' '.join(safe_attrs)}" if safe_attrs else ""
        self._out.append(f"<{low}{attr_str}>")
        if low not in _VOID_TAGS:
            self._open_stack.append(low)

    def handle_endtag(self, tag: str) -> None:
        low = tag.lower()
        if low in _DROP_CONTENT_TAGS:
            if self._drop_depth > 0:
                self._drop_depth -= 1
            return
        if self._drop_depth > 0 or low not in _ALLOWED_TAGS or low in _VOID_TAGS:
            return
        if low in self._open_stack:
            while self._open_stack:
                top = self._open_stack.pop()
                self._out.append(f"</{top}>")
                if top == low:
                    break

    def handle_data(self, data: str) -> None:
        if self._drop_depth > 0:
            return
        self._out.append(html.escape(data, quote=False))

    def handle_entityref(self, name: str) -> None:
        if self._drop_depth > 0:
            return
        self._out.append(f"&{name};")

    def handle_charref(self, name: str) -> None:
        if self._drop_depth > 0:
            return
        self._out.append(f"&#{name};")

    def get_html(self) -> str:
        while self._open_stack:
            self._out.append(f"</{self._open_stack.pop()}>")
        return "".join(self._out).strip()


def sanitize_briefing_html(raw_html: str) -> str:
    """Sanitize an HTML fragment through the strict allowlist parser."""
    if not raw_html or not raw_html.strip():
        return ""
    cleaned = _FENCE_RE.sub("", raw_html.strip()).strip()
    parser = _AllowlistHTMLSanitizer()
    parser.feed(cleaned)
    parser.close()
    return parser.get_html()


def _inline_md_to_html(line: str) -> str:
    escaped = html.escape(line, quote=False)
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
    return escaped


def markdown_to_safe_html(title: str, summary: str, details_md: str) -> str:
    """Deterministic Markdown-to-HTML fallback when LLM formatting is unavailable."""
    body_src = (details_md or "").strip() or (summary or "").strip() or title
    parts: list[str] = ['<section class="briefing-section">']
    in_list = False
    for raw_line in body_src.splitlines():
        line = raw_line.strip()
        if not line:
            if in_list:
                parts.append("</ul>")
                in_list = False
            continue
        if line.startswith("### "):
            if in_list:
                parts.append("</ul>")
                in_list = False
            parts.append(f"<h4>{_inline_md_to_html(line[4:])}</h4>")
        elif line.startswith("## ") or line.startswith("# "):
            if in_list:
                parts.append("</ul>")
                in_list = False
            txt = line[3:] if line.startswith("## ") else line[2:]
            parts.append(f"<h3>{_inline_md_to_html(txt)}</h3>")
        elif line.startswith(("- ", "* ", "• ")):
            if not in_list:
                parts.append("<ul>")
                in_list = True
            parts.append(f"<li>{_inline_md_to_html(line[2:])}</li>")
        else:
            if in_list:
                parts.append("</ul>")
                in_list = False
            parts.append(f"<p>{_inline_md_to_html(line)}</p>")
    if in_list:
        parts.append("</ul>")
    parts.append("</section>")
    return sanitize_briefing_html("\n".join(parts))


class BriefingMinionService:
    """Hub-hosted OOB Minion for HTML briefings, Attention Hub, push relay & Scout review."""

    def __init__(
        self,
        *,
        settings: Settings,
        vault: CredentialVault,
        push_service: Any | None = None,
        on_event: Callable[[str, dict[str, Any]], None] | None = None,
        llm_fn: Callable[[str, str], Any] | None = None,
    ) -> None:
        self._settings = settings
        self._vault = vault
        self._push = push_service
        self._on_event = on_event
        self._llm_fn = llm_fn
        self._working = False
        self._last_activity_monotonic = 0.0
        self._reported_sleeping = bool(settings.lazy_boot_specialists)

    @property
    def is_working(self) -> bool:
        return self._working

    @property
    def status(self) -> str:
        if self._working:
            return "working"
        if self._settings.lazy_boot_specialists and self._reported_sleeping:
            return "sleeping"
        return "online"

    def check_idle_sleep(self) -> bool:
        """Transition briefing-minion back to sleeping after configured idle timeout."""
        if not self._settings.lazy_boot_specialists or self._working or self._reported_sleeping:
            return False
        idle_sec = self._settings.worker_idle_reap_sec
        if idle_sec <= 0 or self._last_activity_monotonic <= 0.0:
            return False
        if (time.monotonic() - self._last_activity_monotonic) >= idle_sec:
            self._reported_sleeping = True
            self._emit("bot.status_changed", {"agent_id": BRIEFING_MINION_ID, "status": "sleeping"})
            return True
        return False

    def _emit(self, event_type: str, data: dict[str, Any]) -> None:
        if self._on_event is not None:
            with suppress(Exception):
                self._on_event(event_type, data)

    async def _resolve_llm_config(self) -> LLMEndpointConfig | None:
        """Resolve briefing-minion's configured LLM endpoint from registry.db (or Hub defaults)."""
        try:
            reg_db = self._settings.control_db_path("registry")
            records = await fetch_agent_boot_records(
                reg_db, BRIEFING_MINION_ID, self._settings.default_llm_endpoint_id
            )
            if records is not None:
                rt = records["runtime"]
                ep_row = records["endpoint"]
                ep_id = str(records["endpoint_id"])
                if ep_row is not None:
                    provider_type: LLMProviderType = ep_row["provider_type"]
                    base_url: str | None = ep_row["base_url"] or None
                    model_name = str(
                        rt["model_name"]
                        or ep_row["default_model"]
                        or self._settings.default_llm_model
                    )
                else:
                    provider_type = "openai_compatible"
                    base_url = self._settings.default_llm_base_url
                    model_name = str(rt["model_name"] or self._settings.default_llm_model)
                api_key: SecretStr | None = self._settings.default_llm_api_key
                secret_raw = await self._vault.get_secret("llm_provider", ep_id, "api_key")
                if secret_raw:
                    api_key = SecretStr(secret_raw)
                return LLMEndpointConfig(
                    endpoint_id=ep_id,
                    provider_type=provider_type,
                    model_name=model_name,
                    base_url=base_url,
                    api_key=api_key,
                    read_timeout_sec=600.0,
                    model_params={"temperature": 0.1},
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("briefing_minion_resolve_llm_fallback", error=type(exc).__name__)

        if not self._settings.default_llm_base_url and not self._settings.default_llm_model:
            return None
        provider: LLMProviderType = "openai_compatible"
        return LLMEndpointConfig(
            endpoint_id=self._settings.default_llm_endpoint_id,
            provider_type=provider,
            model_name=self._settings.default_llm_model,
            base_url=self._settings.default_llm_base_url,
            api_key=self._settings.default_llm_api_key,
            read_timeout_sec=600.0,
            model_params={"temperature": 0.1},
        )

    async def _call_llm(self, system_prompt: str, user_prompt: str) -> str:
        if self._llm_fn is not None:
            res = self._llm_fn(system_prompt, user_prompt)
            if hasattr(res, "__await__"):
                res = await res
            return str(res or "")
        cfg = await self._resolve_llm_config()
        if cfg is None:
            raise RuntimeError("No LLM endpoint configured for briefing-minion")
        model = ModelFactory.build_chat_model(cfg)
        with enable_thinking_context(False):
            resp = await model.ainvoke(
                [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
            )
        return str(getattr(resp, "content", resp) or "")

    # --- OOB Tool 1: format_briefing_html ---

    async def format_briefing_html(
        self,
        *,
        title: str,
        summary: str,
        details_md: str = "",
        severity: str = "info",
        source_name: str = "",
        caller_agent_id: str = "hub",
    ) -> tuple[str, bool]:
        """Convert Markdown/raw briefing content into sanitized semantic HTML.

        Returns `(safe_html, used_fallback)`.
        """
        self._working = True
        self._reported_sleeping = False
        corr_id = new_ulid("cor")
        self._emit("bot.status_changed", {"agent_id": BRIEFING_MINION_ID, "status": "working"})
        self._emit(
            "mesh.message_routed",
            {
                "packet_id": new_ulid("pkt"),
                "correlation_id": corr_id,
                "from": caller_agent_id,
                "to": BRIEFING_MINION_ID,
                "active": True,
                "phase": "sent",
                "direction": "outbound",
                "label": "Formatting HTML…",
            },
        )
        try:
            prompt_files = read_bot_prompt_files(BRIEFING_MINION_ID, settings=self._settings)
            sys_prompt = str(prompt_files.get("prompt_md") or "").strip() or (
                "Convert the briefing into a clean, compact semantic HTML fragment "
                "without scripts or styles."
            )
            user_prompt = (
                f"Source: {source_name or caller_agent_id}\n"
                f"Severity: {severity}\n"
                f"Title: {title}\n"
                f"Summary: {summary}\n\n"
                f"Details:\n{(details_md or summary)[:6000]}"
            )
            raw_html = await self._call_llm(sys_prompt, user_prompt)
            safe = sanitize_briefing_html(raw_html)
            if safe:
                return safe, False
        except Exception as exc:  # noqa: BLE001
            logger.warning("briefing_minion_html_fallback", error=type(exc).__name__)
        finally:
            self._working = False
            self._last_activity_monotonic = time.monotonic()
            self._emit("bot.status_changed", {"agent_id": BRIEFING_MINION_ID, "status": "online"})
            self._emit(
                "mesh.message_routed",
                {
                    "packet_id": new_ulid("pkt"),
                    "correlation_id": corr_id,
                    "from": BRIEFING_MINION_ID,
                    "to": caller_agent_id,
                    "active": False,
                    "phase": "replied",
                    "direction": "inbound",
                    "label": "Briefing ready",
                },
            )
        return markdown_to_safe_html(title, summary, details_md), True

    # --- OOB Tool 2: publish_attention_item ---

    async def publish_attention_item(
        self,
        *,
        source_type: str,
        source_id: str,
        source_name: str,
        title: str,
        summary: str,
        details_md: str = "",
        details_html: str = "",
        severity: str = "info",
        owner_user_id: str | None = None,
        visibility: str = "shared",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Persist Attention Hub item, prune unpinned rows (>30d), and broadcast WS update."""
        auto_db = self._settings.control_db_path("automation")
        item_id = new_ulid("att")
        safe_html = (
            sanitize_briefing_html(details_html)
            if details_html
            else markdown_to_safe_html(title, summary, details_md)
        )
        row = await insert_attention_item(
            auto_db,
            item_id=item_id,
            source_type=source_type,
            source_id=source_id,
            source_name=source_name,
            title=title[:180],
            summary=summary[:500],
            details_md=details_md,
            details_html=safe_html,
            severity=severity,
            owner_user_id=owner_user_id,
            visibility=visibility,
            metadata_json=json.dumps(metadata or {}, ensure_ascii=False),
        )
        with suppress(Exception):
            await prune_old_attention_items(auto_db, days=30)
        unread_count = await count_unread_attention(auto_db)
        self._emit(
            "attention.created",
            {
                "id": item_id,
                "source_type": row["source_type"],
                "source_id": source_id,
                "source_name": source_name,
                "title": row["title"],
                "summary": row["summary"],
                "severity": row["severity"],
                "unread_count": unread_count,
                "owner_user_id": owner_user_id,
                "visibility": visibility,
            },
        )
        return row

    # --- OOB Tool 3: send_push_alert ---

    async def send_push_alert(
        self,
        *,
        title: str,
        summary: str,
        severity: str = "info",
        attention_id: str = "",
        source_id: str = "",
    ) -> dict[str, Any]:
        """Relay an Attention Hub item to the Push Notification channel when configured."""
        if self._push is None or not getattr(self._push, "enabled", False) or not summary:
            return {"delivered": False, "reason": "disabled"}
        prio = (
            "urgent"
            if severity in ("urgent", "critical", "error")
            else ("high" if severity == "warning" else "default")
        )
        res = await self._push.send(
            title=title[:120] or f"Alberto ({source_id or 'Attention'})",
            body=summary[:500],
            priority=prio,
            tags=[severity],
            data={
                "attention_id": attention_id,
                "source_id": source_id,
                "severity": severity,
            },
        )
        return dict(res)

    # --- Orchestrated Pipeline: format_and_publish ---

    async def format_and_publish(
        self,
        *,
        source_type: str,
        source_id: str,
        source_name: str,
        title: str,
        summary: str,
        details_md: str = "",
        details_html: str = "",
        severity: str = "info",
        owner_user_id: str | None = None,
        visibility: str = "shared",
        metadata: dict[str, Any] | None = None,
        suppress_push: bool = False,
        caller_agent_id: str | None = None,
    ) -> dict[str, Any]:
        """Run Attention Hub ingestion pipeline: HTML format -> persist -> WS -> mobile push."""
        used_fallback = False
        final_html = details_html
        if not final_html:
            final_html, used_fallback = await self.format_briefing_html(
                title=title,
                summary=summary,
                details_md=details_md,
                severity=severity,
                source_name=source_name,
                caller_agent_id=caller_agent_id or source_id,
            )
        item = await self.publish_attention_item(
            source_type=source_type,
            source_id=source_id,
            source_name=source_name,
            title=title,
            summary=summary,
            details_md=details_md,
            details_html=final_html,
            severity=severity,
            owner_user_id=owner_user_id,
            visibility=visibility,
            metadata=metadata,
        )
        push_res: dict[str, Any] = {"delivered": False, "reason": "quiet_hours"}
        if not suppress_push:
            push_res = await self.send_push_alert(
                title=item["title"],
                summary=item["summary"],
                severity=item["severity"],
                attention_id=str(item["id"]),
                source_id=source_id,
            )
        return {
            "item": item,
            "used_fallback": used_fallback,
            "push": push_res,
        }

    # --- OOB Tool 4: analyze_scout_prompt ---

    async def analyze_scout_prompt(
        self,
        *,
        name: str,
        fetch_prompt: str,
        analysis_prompt: str,
        cron_expr: str,
        thinking_mode: str,
        pinned_bot_ids: list[str],
        available_bots: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Review & rectify a draft Scout's prompts against the live connected specialist roster."""
        roster_lines = [
            f"- {b['id']} | {b.get('name', b['id'])} "
            f"({b.get('category', 'utility')}) — {b.get('summary', '')}"
            for b in available_bots
        ]
        roster_blob = (
            "\n".join(roster_lines) if roster_lines else "(no active specialist bots connected)"
        )
        user_prompt = (
            f"Scout Name: {name or '(unnamed)'}\n"
            f"Cron Expression: {cron_expr}\n"
            f"Thinking Mode: {thinking_mode}\n"
            f"Pinned Bots: {pinned_bot_ids if pinned_bot_ids else 'Auto (from prompt)'}\n"
            f"Draft Fetch Prompt:\n{fetch_prompt}\n\n"
            f"Draft Analysis Prompt:\n{analysis_prompt}\n\n"
            f"Connected Active Specialist Roster:\n{roster_blob}"
        )

        self._working = True
        self._reported_sleeping = False
        self._emit("bot.status_changed", {"agent_id": BRIEFING_MINION_ID, "status": "working"})
        try:
            raw = await self._call_llm(_ANALYZE_PROMPT_SYSTEM, user_prompt)
            text = raw.strip()
            m = _JSON_BLOCK_RE.search(text)
            if m:
                text = m.group(0)
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                valid_ids = {str(b["id"]) for b in available_bots}
                matched = [
                    str(x) for x in (parsed.get("matched_bots") or []) if str(x) in valid_ids
                ]
                rec_mode = str(parsed.get("recommended_thinking_mode") or "fast").lower()
                if rec_mode not in ("fast", "butler", "deep"):
                    rec_mode = "fast"
                return {
                    "status": "good" if parsed.get("status") == "good" else "needs_changes",
                    "matched_bots": matched,
                    "missing_capabilities": [
                        str(x) for x in (parsed.get("missing_capabilities") or [])
                    ],
                    "warnings": [str(x) for x in (parsed.get("warnings") or [])],
                    "suggested_fetch_prompt": str(
                        parsed.get("suggested_fetch_prompt") or fetch_prompt
                    ).strip(),
                    "suggested_analysis_prompt": str(
                        parsed.get("suggested_analysis_prompt") or analysis_prompt
                    ).strip(),
                    "recommended_thinking_mode": rec_mode,
                    "used_fallback": False,
                }
        except Exception as exc:  # noqa: BLE001
            logger.warning("briefing_minion_analyze_prompt_fallback", error=type(exc).__name__)
        finally:
            self._working = False
            self._last_activity_monotonic = time.monotonic()
            self._emit("bot.status_changed", {"agent_id": BRIEFING_MINION_ID, "status": "online"})

        # Deterministic heuristic fallback when LLM is offline
        warnings: list[str] = []
        if not available_bots:
            warnings.append("No active integration bots are connected yet.")
        if len((fetch_prompt or "").strip()) < 12:
            warnings.append("Fetch prompt is very short — describe what data to retrieve.")
        if len((analysis_prompt or "").strip()) < 15:
            warnings.append(
                "Analysis prompt is short — specify what should trigger an alert vs be ignored."
            )
        if thinking_mode == "deep" and cron_expr.startswith("*/"):
            warnings.append(
                "Frequent cron with Deep thinking can saturate local oMLX — consider Fast mode."
            )
        return {
            "status": "needs_changes" if warnings else "good",
            "matched_bots": [
                b for b in pinned_bot_ids if any(x["id"] == b for x in available_bots)
            ],
            "missing_capabilities": [],
            "warnings": warnings,
            "suggested_fetch_prompt": fetch_prompt.strip(),
            "suggested_analysis_prompt": analysis_prompt.strip(),
            "recommended_thinking_mode": "fast"
            if thinking_mode == "deep" and cron_expr.startswith("*/")
            else thinking_mode,
            "used_fallback": True,
        }
