"""Loopback A2A 1.4.0 FastAPI server and ButlerAgentExecutor for reusable bot workers."""

from __future__ import annotations

import asyncio
import hmac
import os
import re
import signal
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from a2a.server.agent_execution.agent_executor import AgentExecutor
from a2a.server.agent_execution.context import RequestContext
from a2a.server.events.event_queue import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes.agent_card_routes import create_agent_card_routes
from a2a.server.routes.fastapi_routes import add_a2a_routes_to_fastapi
from a2a.server.routes.jsonrpc_routes import create_jsonrpc_routes
from a2a.server.tasks.inmemory_task_store import InMemoryTaskStore
from a2a.server.tasks.task_updater import TaskUpdater
from a2a.types.a2a_pb2 import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentSkill,
    Part,
    Task,
    TaskState,
    TaskStatus,
)
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command
from pydantic import BaseModel

from alberto.agents.butler.master_graph import AskBotFn, DiscoverAgentsFn
from alberto.core.compaction_ctx import (
    DEFAULT_COMPACT_RATIO,
    DEFAULT_KEEP_RECENT,
    estimate_transcript_tokens,
    resolve_context_window,
    session_compaction_summary_context,
)
from alberto.core.compaction_ctx import (
    deterministic_fallback_summary as _deterministic_fallback_summary,
)
from alberto.core.fs import ensure_secure_dir
from alberto.core.logging import get_logger
from alberto.models.domain.worker import WorkerBootBundle
from alberto.worker.adapters import build_runtime_graph
from alberto.worker.mcp_manager import MCPClientManager
from alberto.worker.model_factory import (
    ModelFactory,
    enable_thinking_context,
    is_subagent_thinking_enabled,
    is_voice_mode_enabled,
    subagent_thinking_context,
    voice_mode_context,
)
from alberto.worker.sessions import SessionStore
from alberto.worker.usage import AsyncUsageCallback, UsageLedger

logger = get_logger(__name__)

_PUBLIC_PATHS = frozenset({"/health", "/.well-known/agent-card.json"})
_USER_MSG_MARKER = "\n\n[User Message]\n"
_SECRET_REDACT_RE = re.compile(
    r"(Bearer\s+[A-Za-z0-9._\-]+|sk-[A-Za-z0-9_\-]{8,}|api[_-]?key[\"']?\s*[:=]\s*[\"']?[^\s\"',}]+)",
    re.IGNORECASE,
)


def _summarize_worker_error(exc: Exception) -> str:
    """Return a concise, secret-redacted error summary for logs and A2A failure messages."""
    raw = " ".join(str(exc).split())
    sanitized = _SECRET_REDACT_RE.sub("[REDACTED]", raw)
    lowered = sanitized.lower()
    if any(
        needle in lowered
        for needle in ("prompt too long", "exceeds max context", "context window", "context length")
    ):
        snippet = sanitized[:180].rstrip()
        return f"Worker execution error ({type(exc).__name__} — context limit): {snippet}"
    if sanitized:
        snippet = sanitized[:180].rstrip()
        return f"Worker execution error ({type(exc).__name__}): {snippet}"
    return f"Worker execution error ({type(exc).__name__})."


def _strip_injected_memory_context(text: str) -> str:
    """Strip Hub-injected pre-turn context blocks so only the user's actual message is displayed."""
    if (
        text.startswith("[Relevant Memory Context]\n") or text.startswith("[Speaker: ")
    ) and _USER_MSG_MARKER in text:
        return text.split(_USER_MSG_MARKER, 1)[1].strip()
    return text


class ResumeRequest(BaseModel):
    approved: bool
    tool_args_hash: str | None = None
    enable_thinking: bool | None = None
    enable_subagent_thinking: bool | None = None


class CompactSessionRequest(BaseModel):
    force: bool = True
    keep_recent: int | None = None
    viewer_user_id: str | None = None


def _content_to_text(content: Any, extra: dict[str, Any] | None = None) -> str:
    _ = extra  # Never surface raw reasoning_content as user-visible reply text
    if isinstance(content, str) and content.strip():
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str) and item.strip():
                parts.append(item.strip())
            elif isinstance(item, dict) and item.get("text"):
                parts.append(str(item["text"]).strip())
        if parts:
            return "\n".join(parts)
    return ""


_TOOL_CALL_OPEN = "<|tool_call>"
_TOOL_CALL_CLOSE = "<tool_call|>"


class _ToolCallTagFilter:
    """Chunk-safe streaming filter suppressing Gemma `<|tool_call>...<tool_call|>` blocks."""

    def __init__(self) -> None:
        self._buf = ""
        self._in_tag = False

    def feed(self, delta: str) -> str:
        if not delta:
            return ""
        self._buf += delta
        out: list[str] = []
        while self._buf:
            if self._in_tag:
                end_idx = self._buf.find(_TOOL_CALL_CLOSE)
                if end_idx == -1:
                    # Keep only a tail long enough to match a split closing tag
                    keep = len(_TOOL_CALL_CLOSE) - 1
                    if len(self._buf) > keep:
                        self._buf = self._buf[-keep:]
                    break
                self._buf = self._buf[end_idx + len(_TOOL_CALL_CLOSE) :]
                self._in_tag = False
                continue

            start_idx = self._buf.find(_TOOL_CALL_OPEN)
            if start_idx != -1:
                if start_idx > 0:
                    out.append(self._buf[:start_idx])
                self._buf = self._buf[start_idx + len(_TOOL_CALL_OPEN) :]
                self._in_tag = True
                continue

            # Hold back a trailing prefix that could start `<|tool_call>` in the next chunk
            hold = 0
            max_check = min(len(self._buf), len(_TOOL_CALL_OPEN) - 1)
            for k in range(max_check, 0, -1):
                if self._buf.endswith(_TOOL_CALL_OPEN[:k]):
                    hold = k
                    break
            if hold > 0:
                emit = self._buf[:-hold]
                self._buf = self._buf[-hold:]
                if emit:
                    out.append(emit)
                break
            out.append(self._buf)
            self._buf = ""
        return "".join(out)

    def flush(self) -> str:
        if self._in_tag:
            self._buf = ""
            return ""
        rem = self._buf
        self._buf = ""
        return rem


def _chunk_text_delta(msg: Any) -> str:
    """Extract user-visible text delta from a streaming LLM chunk (no reasoning/final msg)."""
    if not isinstance(msg, AIMessageChunk):
        return ""
    content = getattr(msg, "content", None)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type", "text") == "text" and item.get("text"):
                parts.append(str(item["text"]))
        return "".join(parts)
    return ""


def _extract_reply_text(result: Any) -> str:
    if isinstance(result, dict):
        messages = result.get("messages") or []
        for msg in reversed(messages):
            if isinstance(msg, AIMessage):
                text = _content_to_text(msg.content, getattr(msg, "additional_kwargs", None))
                if text:
                    return text
        if messages:
            last = messages[-1]
            text = _content_to_text(
                getattr(last, "content", last), getattr(last, "additional_kwargs", None)
            )
            if text:
                return text
    return str(result) if result else ""


class ButlerAgentExecutor(AgentExecutor):
    """Bridges a2a-sdk 1.4.0 JSON-RPC/SSE requests to a compiled LangGraph worker."""

    def __init__(
        self,
        *,
        bundle: WorkerBootBundle,
        get_graph: Any,
        sessions: SessionStore,
        usage_ledger: UsageLedger,
        hub_token: str = "",
    ) -> None:
        self._bundle = bundle
        self._get_graph = get_graph
        self._sessions = sessions
        self._usage_ledger = usage_ledger
        self._hub_token = hub_token
        self._active_tasks: dict[str, asyncio.Task[Any]] = {}
        # Exact per-turn LLM usage (prompt/completion tokens) keyed by session/context id
        self.last_turn_usage: dict[str, dict[str, Any]] = {}
        # Last turn's thinking flags keyed by context_id so HITL resume preserves them
        self.last_turn_thinking: dict[str, tuple[bool, bool]] = {}

    async def _invoke_compaction_minion(
        self,
        turns: list[dict[str, str]],
        existing_summary: str,
        *,
        max_summary_chars: int = 1800,
    ) -> tuple[str, bool]:
        """Call Hub-hosted Compaction Minion; fall back deterministically if Hub unavailable."""
        hub_url = (self._bundle.hub_url or "").rstrip("/")
        if hub_url and self._hub_token:
            import httpx

            try:
                async with httpx.AsyncClient(timeout=45.0) as cli:
                    resp = await cli.post(
                        f"{hub_url}/internal/minions/compaction/compact",
                        json={
                            "turns": turns,
                            "existing_summary": existing_summary,
                            "max_summary_chars": max_summary_chars,
                        },
                        headers={"Authorization": f"Bearer {self._hub_token}"},
                    )
                    resp.raise_for_status()
                    data = resp.json()
                    summary = str(data.get("summary") or "").strip()
                    if summary:
                        return summary, bool(data.get("used_fallback", False))
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "worker_compaction_hub_fallback",
                    agent_id=self._bundle.agent_id,
                    error=type(exc).__name__,
                )
        fallback = _deterministic_fallback_summary(
            turns, existing_summary, max_chars=max_summary_chars
        )
        return fallback, True

    async def compact_session(
        self,
        session_id: str,
        *,
        force: bool = False,
        keep_recent: int | None = None,
    ) -> dict[str, Any]:
        """Compact older messages of a session into a rolling [Conversation Summary].

        Never deletes or modifies rows in `messages` (UI scrollback stays 100% intact).
        """
        msgs = await self._sessions.list_messages(session_id, limit=5000)
        comp = await self._sessions.get_compaction(session_id)
        prev_summary = str(comp.get("summary") or "") if comp else ""
        prev_count = int(comp.get("compacted_message_count") or 0) if comp else 0
        if prev_count > len(msgs):
            prev_count = 0

        from alberto.models.domain.llm import resolve_token_budget

        budget = resolve_token_budget(self._bundle.model_spec.primary.model_params)
        context_window = budget.context_window or resolve_context_window(
            self._bundle.model_spec.primary.model_name
        )
        uncompacted = msgs[prev_count:]
        uncompacted_turns = [
            {
                "role": str(m.get("role") or "user"),
                "content": _strip_injected_memory_context(str(m.get("content") or "")),
            }
            for m in uncompacted
        ]
        tokens_before = estimate_transcript_tokens(uncompacted_turns, prev_summary)
        fill_before = min(100, round((tokens_before / max(context_window, 1)) * 100))

        keep = keep_recent if keep_recent is not None else (4 if force else DEFAULT_KEEP_RECENT)
        keep = max(0, keep)

        if not force:
            threshold = int(context_window * (budget.compact_ratio or DEFAULT_COMPACT_RATIO))
            if tokens_before < threshold or len(uncompacted_turns) <= keep:
                return {
                    "compacted": False,
                    "session_id": session_id,
                    "summary": prev_summary,
                    "compacted_message_count": prev_count,
                    "tokens_before": tokens_before,
                    "tokens_after": tokens_before,
                    "saved_tokens": 0,
                    "context_window": context_window,
                    "context_fill_pct": fill_before,
                    "used_fallback": False,
                }

        if len(uncompacted_turns) <= keep:
            return {
                "compacted": False,
                "session_id": session_id,
                "summary": prev_summary,
                "compacted_message_count": prev_count,
                "tokens_before": tokens_before,
                "tokens_after": tokens_before,
                "saved_tokens": 0,
                "context_window": context_window,
                "context_fill_pct": fill_before,
                "used_fallback": False,
                "message": "Conversation is already compact.",
            }

        split_idx = len(uncompacted_turns) - keep if keep > 0 else len(uncompacted_turns)
        to_fold = uncompacted_turns[:split_idx]
        kept_tail = uncompacted_turns[split_idx:]
        new_summary, used_fallback = await self._invoke_compaction_minion(
            to_fold,
            prev_summary,
            max_summary_chars=budget.max_summary_chars,
        )
        new_count = prev_count + len(to_fold)
        tokens_after = estimate_transcript_tokens(kept_tail, new_summary)
        saved_tokens = max(0, tokens_before - tokens_after)
        fill_after = min(100, round((tokens_after / max(context_window, 1)) * 100))

        await self._sessions.upsert_compaction(
            session_id=session_id,
            summary=new_summary,
            compacted_message_count=new_count,
            tokens_before=tokens_before,
            tokens_after=tokens_after,
        )
        return {
            "compacted": True,
            "session_id": session_id,
            "summary": new_summary,
            "compacted_message_count": new_count,
            "tokens_before": tokens_before,
            "tokens_after": tokens_after,
            "saved_tokens": saved_tokens,
            "context_window": context_window,
            "context_fill_pct": fill_after,
            "used_fallback": used_fallback,
        }

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        task_id = context.task_id or "t_unknown"
        context_id = context.context_id or "default"
        user_text = context.get_user_input().strip()
        updater = TaskUpdater(event_queue, task_id=task_id, context_id=context_id)

        # a2a-sdk 1.4.0 requires an initial Task event before TaskStatusUpdateEvent
        await event_queue.enqueue_event(
            Task(
                id=task_id,
                context_id=context_id,
                status=TaskStatus(state=TaskState.TASK_STATE_SUBMITTED),
            )
        )
        await updater.start_work()

        display_user_text = _strip_injected_memory_context(user_text)
        raw_meta = getattr(context.message, "metadata", None)
        caller_user_id = "usr_primary"
        turn_enable_thinking = True
        turn_enable_subagent_thinking = False
        turn_voice_mode = False
        if raw_meta is not None:
            if isinstance(raw_meta, dict):
                caller_user_id = str(raw_meta.get("user_id") or "usr_primary")
                if "enable_thinking" in raw_meta:
                    turn_enable_thinking = bool(raw_meta["enable_thinking"])
                if "enable_subagent_thinking" in raw_meta:
                    turn_enable_subagent_thinking = bool(raw_meta["enable_subagent_thinking"])
                if "voice_mode" in raw_meta:
                    turn_voice_mode = bool(raw_meta["voice_mode"])
            else:
                if "user_id" in raw_meta:
                    caller_user_id = str(raw_meta["user_id"] or "usr_primary")
                if "enable_thinking" in raw_meta:
                    turn_enable_thinking = bool(raw_meta["enable_thinking"])
                if "enable_subagent_thinking" in raw_meta:
                    turn_enable_subagent_thinking = bool(raw_meta["enable_subagent_thinking"])
                if "voice_mode" in raw_meta:
                    turn_voice_mode = bool(raw_meta["voice_mode"])
        self.last_turn_thinking[context_id] = (
            turn_enable_thinking,
            turn_enable_subagent_thinking,
        )
        await self._sessions.ensure_session(
            context_id, title=display_user_text[:60], user_id=caller_user_id
        )
        await self._sessions.set_session_status(context_id, "running", last_a2a_task_id=task_id)
        await self._sessions.append_message(
            session_id=context_id,
            role="user",
            content=display_user_text,
            a2a_task_id=task_id,
        )

        usage_cb = AsyncUsageCallback(
            ledger=self._usage_ledger,
            session_id=context_id,
            llm_endpoint_id=self._bundle.model_spec.primary.endpoint_id,
            provider_type=self._bundle.model_spec.primary.provider_type,
            model_name=self._bundle.model_spec.primary.model_name,
        )

        streamed_chunks: list[str] = []
        self.last_turn_usage.pop(context_id, None)

        active_summary = ""
        try:
            await self.compact_session(context_id, force=False)
            comp_row = await self._sessions.get_compaction(context_id)
            if comp_row is not None:
                active_summary = str(comp_row.get("summary") or "")
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "worker_auto_compaction_skipped",
                agent_id=self._bundle.agent_id,
                error=type(exc).__name__,
            )

        async def _run_graph() -> Any:
            with (
                enable_thinking_context(turn_enable_thinking),
                subagent_thinking_context(turn_enable_subagent_thinking),
                voice_mode_context(turn_voice_mode),
                session_compaction_summary_context(active_summary),
            ):
                return await _run_graph_inner()

        async def _run_graph_inner() -> Any:
            from alberto.models.domain.llm import resolve_token_budget

            graph = await self._get_graph()
            _budget = resolve_token_budget(self._bundle.model_spec.primary.model_params)
            _eff_iters = (
                _budget.max_iterations_override
                if _budget.max_iterations_override is not None
                else self._bundle.max_iterations
            )
            cfg: dict[str, Any] = {
                "configurable": {"thread_id": context_id},
                "callbacks": [usage_cb],
                "recursion_limit": max(_eff_iters * 3, 15),
            }
            import os
            from datetime import UTC, datetime
            from zoneinfo import ZoneInfo

            tz_name = os.environ.get("ALBERTO_HOUSE_TIMEZONE", "UTC").strip() or "UTC"
            try:
                now_local = datetime.now(ZoneInfo(tz_name))
            except Exception:
                now_local = datetime.now(UTC)
                tz_name = "UTC"
            time_ctx = (
                f"[Current date/time: {now_local.strftime('%A, %Y-%m-%d %H:%M %Z')} ({tz_name})]\n"
            )
            inp = {"messages": [HumanMessage(content=f"{time_ctx}{user_text}")]}
            if hasattr(graph, "astream"):
                try:
                    last_values: Any = None
                    tag_filter = _ToolCallTagFilter()

                    async def _emit_delegated_delta(delta: str) -> None:
                        safe_delta = tag_filter.feed(delta) if delta else ""
                        if safe_delta:
                            streamed_chunks.append(safe_delta)
                            await updater.update_status(
                                TaskState.TASK_STATE_WORKING,
                                message=updater.new_agent_message([Part(text=safe_delta)]),
                            )

                    from alberto.agents.butler.master_graph import (
                        delegation_stream_emitter_context,
                    )

                    with delegation_stream_emitter_context(_emit_delegated_delta):
                        async for mode, chunk in graph.astream(
                            inp,
                            config=cfg,
                            stream_mode=["messages", "values"],
                        ):
                            if mode == "messages" and isinstance(chunk, tuple) and len(chunk) >= 2:
                                msg_chunk = chunk[0]
                                delta = _chunk_text_delta(msg_chunk)
                                safe_delta = tag_filter.feed(delta) if delta else ""
                                if safe_delta:
                                    streamed_chunks.append(safe_delta)
                                    await updater.update_status(
                                        TaskState.TASK_STATE_WORKING,
                                        message=updater.new_agent_message([Part(text=safe_delta)]),
                                    )
                            elif mode == "values":
                                last_values = chunk
                    tail = tag_filter.flush()
                    if tail:
                        streamed_chunks.append(tail)
                        await updater.update_status(
                            TaskState.TASK_STATE_WORKING,
                            message=updater.new_agent_message([Part(text=tail)]),
                        )
                    if last_values is not None:
                        return last_values
                except TypeError:
                    # Fallback for custom/mock graph overrides without multi-mode astream
                    pass
            return await graph.ainvoke(inp, config=cfg)

        run_task = asyncio.create_task(_run_graph())
        self._active_tasks[task_id] = run_task
        effective_timeout = (
            max(self._bundle.task_timeout_sec * 2, 240)
            if self._bundle.runtime_type == "master_graph"
            else self._bundle.task_timeout_sec
        )
        try:
            result = await asyncio.wait_for(run_task, timeout=effective_timeout)
            graph = await self._get_graph()
            state = (
                await graph.aget_state({"configurable": {"thread_id": context_id}})
                if getattr(graph, "checkpointer", None) is not None
                else None
            )

            # Detect LangGraph HITL interrupt() pause
            if getattr(state, "next", None):
                interrupts = [
                    i.value
                    for t in getattr(state, "tasks", ())
                    for i in getattr(t, "interrupts", ())
                ]
                await self._sessions.set_session_status(
                    context_id, "input_required", last_a2a_task_id=task_id
                )
                if interrupts and isinstance(interrupts[0], dict):
                    import json

                    from alberto.hub.approvals import ApprovalService

                    intr = interrupts[0]
                    t_name = str(intr.get("tool_name", "tool"))
                    t_args_dict = intr.get("tool_args", {})
                    if not isinstance(t_args_dict, dict):
                        t_args_dict = {}
                    created_approval_id = ""
                    hub_url = (self._bundle.hub_url or "").rstrip("/")
                    try:
                        if hub_url and self._hub_token:
                            import httpx

                            async with httpx.AsyncClient(timeout=15.0) as cli:
                                resp = await cli.post(
                                    f"{hub_url}/internal/approvals",
                                    json={
                                        "request_id": task_id,
                                        "thread_id": context_id,
                                        "a2a_task_id": task_id,
                                        "tool_name": t_name,
                                        "tool_args": t_args_dict,
                                        "manifest_version": getattr(
                                            self._bundle, "manifest_version", None
                                        ),
                                        "reason": f"Tool '{t_name}' requires user approval.",
                                    },
                                    headers={"Authorization": f"Bearer {self._hub_token}"},
                                )
                                resp.raise_for_status()
                                created_approval_id = str(resp.json().get("id", ""))
                        else:
                            auto_db = (
                                self._bundle.checkpoints_db_path.parent.parent.parent
                                / "control"
                                / "automation.db"
                            )
                            approval_svc = (
                                ApprovalService(auto_db)
                                if auto_db.parent.is_dir()
                                else ApprovalService.from_settings()
                            )
                            created = await approval_svc.create_approval(
                                request_id=task_id,
                                agent_id=self._bundle.agent_id,
                                thread_id=context_id,
                                a2a_task_id=task_id,
                                tool_name=t_name,
                                tool_args=t_args_dict,
                                manifest_version=getattr(self._bundle, "manifest_version", None),
                                reason=f"Tool '{t_name}' requires user approval.",
                            )
                            created_approval_id = str(created.get("id", ""))
                    except Exception as exc:
                        get_logger("alberto.worker.server").warning(
                            "worker_create_approval_failed",
                            agent_id=self._bundle.agent_id,
                            tool_name=t_name,
                            error=str(exc),
                        )
                    t_args = json.dumps(t_args_dict, indent=2, ensure_ascii=False)
                    id_line = (
                        f"\n\nApproval ID: `{created_approval_id}`" if created_approval_id else ""
                    )
                    msg_text = (
                        f"**Approval Required** — `{t_name}`\n\n```json\n{t_args}\n```{id_line}"
                    )
                elif interrupts:
                    msg_text = f"Approval required: {interrupts[0]}"
                else:
                    msg_text = "Approval required before continuing."
                await updater.requires_input(
                    message=updater.new_agent_message([Part(text=msg_text)])
                )
                return

            reply = _extract_reply_text(result) or "".join(streamed_chunks).strip()
            if usage_cb.turn_totals["llm_calls"] > 0:
                totals = dict(usage_cb.turn_totals)
                dur_sec = max(float(totals["duration_ms"]) / 1000.0, 0.001)
                totals["tokens_per_sec"] = (
                    round(totals["completion_tokens"] / dur_sec, 2)
                    if totals["completion_tokens"] > 0
                    else None
                )
                self.last_turn_usage[context_id] = totals
            await self._sessions.append_message(
                session_id=context_id,
                role="assistant",
                content=reply,
                a2a_task_id=task_id,
            )
            await self._sessions.set_session_status(
                context_id, "completed", last_a2a_task_id=task_id
            )
            await updater.complete(message=updater.new_agent_message([Part(text=reply)]))

        except asyncio.CancelledError:
            await self._sessions.set_session_status(
                context_id, "canceled", last_a2a_task_id=task_id
            )
            await updater.cancel()
        except TimeoutError:
            await self._sessions.set_session_status(context_id, "failed", last_a2a_task_id=task_id)
            await updater.failed(
                message=updater.new_agent_message(
                    [Part(text=f"Task timed out after {effective_timeout}s.")]
                )
            )
        except Exception as exc:  # noqa: BLE001
            summary = _summarize_worker_error(exc)
            logger.exception(
                "worker_execute_failed",
                agent_id=self._bundle.agent_id,
                error_type=type(exc).__name__,
                error_detail=summary,
            )
            await self._sessions.set_session_status(context_id, "failed", last_a2a_task_id=task_id)
            await updater.failed(
                message=updater.new_agent_message([Part(text=summary)])
            )
        finally:
            self._active_tasks.pop(task_id, None)

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        task_id = context.task_id or "t_unknown"
        context_id = context.context_id or "default"
        running = self._active_tasks.get(task_id)
        if running is not None and not running.done():
            running.cancel()
        updater = TaskUpdater(event_queue, task_id=task_id, context_id=context_id)
        await updater.cancel()


def create_worker_app(
    bundle: WorkerBootBundle,
    *,
    bearer_token: str,
    hub_token: str = "",
    graph_override: Any = None,
    discover_agents: DiscoverAgentsFn | None = None,
    ask_bot: AskBotFn | None = None,
) -> FastAPI:
    """Construct the FastAPI + A2A 1.4.0 loopback server for a single bot worker."""
    sessions = SessionStore(bundle.sessions_db_path)
    usage_ledger = UsageLedger(bundle.sessions_db_path)
    ready_event = asyncio.Event()
    state_box: dict[str, Any] = {
        "graph": graph_override,
        "mcp_mgr": None,
        "error": None,
        "recovered_on_boot": 0,
    }

    async def _get_graph() -> Any:
        await ready_event.wait()
        if state_box["error"] is not None:
            raise RuntimeError(f"Worker runtime failed to initialize: {state_box['error']}")
        return state_box["graph"]

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        mcp_mgr: MCPClientManager | None = None
        saver_cm: Any = None
        try:
            if not bundle.checkpoints_db_path.parent.exists():
                ensure_secure_dir(bundle.checkpoints_db_path.parent, mode=0o2770)
            state_box["recovered_on_boot"] = await sessions.initialize()

            if graph_override is None:
                if bundle.mcp_servers:
                    from mcp.client.stdio import get_default_environment

                    effective_servers = []
                    for srv in bundle.mcp_servers:
                        merged_env = dict(get_default_environment())
                        merged_env.update(srv.env)
                        if (
                            srv.server_id
                            in ("memory-mcp", "admin-mcp", "helpers-mcp", "clock-mcp")
                            and hub_token
                        ):
                            merged_env["ALBERTO_HUB_TOKEN"] = hub_token
                            if bundle.hub_url:
                                merged_env["ALBERTO_HUB_URL"] = bundle.hub_url
                        effective_servers.append(srv.model_copy(update={"env": merged_env}))
                    from alberto.models.domain.llm import resolve_token_budget

                    budget = resolve_token_budget(bundle.model_spec.primary.model_params)
                    mcp_mgr = MCPClientManager(
                        effective_servers,
                        bundle.tool_permissions,
                        tool_timeout_sec=budget.tool_timeout_sec,
                        max_result_chars=budget.max_tool_result_chars,
                        preview_chars=budget.tool_preview_chars,
                        deferred_threshold=budget.deferred_tool_threshold,
                        deferred_schema_bytes=budget.deferred_schema_bytes,
                        tool_desc_max_len=budget.tool_desc_max_len,
                    )
                    await mcp_mgr.connect()
                    state_box["mcp_mgr"] = mcp_mgr
                    tools = mcp_mgr.build_langchain_tools()
                    if tools:
                        tools.append(mcp_mgr.scratchpad.build_read_tool())
                else:
                    tools = []

                saver_cm = AsyncSqliteSaver.from_conn_string(str(bundle.checkpoints_db_path))
                checkpointer = await saver_cm.__aenter__()
                model = ModelFactory.build_chat_model(bundle.model_spec.primary)

                eff_discover = discover_agents
                eff_ask = ask_bot
                if bundle.runtime_type == "master_graph":
                    import json

                    import httpx

                    from alberto.models.domain.worker import CandidateAgentMeta

                    hub_url = (bundle.hub_url or "http://127.0.0.1:8000").rstrip("/")
                    hub_headers = {"Authorization": f"Bearer {hub_token}"} if hub_token else {}

                    if eff_discover is None:

                        async def _hub_discover() -> list[CandidateAgentMeta]:
                            async with httpx.AsyncClient(timeout=15.0) as cli:
                                resp = await cli.post(
                                    f"{hub_url}/internal/mcp/master",
                                    json={"tool": "discover_agents", "arguments": {}},
                                    headers=hub_headers,
                                )
                                resp.raise_for_status()
                                items = resp.json().get("agents", [])
                                return [CandidateAgentMeta.model_validate(a) for a in items]

                        eff_discover = _hub_discover

                    if eff_ask is None:

                        async def _hub_ask(target_agent_id: str, instruction: str) -> str:
                            from alberto.agents.butler.master_graph import (
                                get_delegation_stream_emitter,
                                is_delegation_stream_allowed,
                            )

                            ask_timeout = max(float(bundle.task_timeout_sec) + 60.0, 180.0)
                            req_payload = {
                                "tool": "ask_bot",
                                "arguments": {
                                    "agent_id": target_agent_id,
                                    "instruction": instruction,
                                    "enable_thinking": is_subagent_thinking_enabled(),
                                    "voice_mode": is_voice_mode_enabled(),
                                },
                            }
                            emitter = (
                                get_delegation_stream_emitter()
                                if is_delegation_stream_allowed()
                                else None
                            )
                            if emitter is not None:
                                async with httpx.AsyncClient(timeout=ask_timeout) as cli:
                                    async with cli.stream(
                                        "POST",
                                        f"{hub_url}/internal/mcp/master/stream",
                                        json=req_payload,
                                        headers=hub_headers,
                                    ) as resp:
                                        resp.raise_for_status()
                                        res: dict[str, Any] = {}
                                        async for raw_line in resp.aiter_lines():
                                            line = raw_line.strip()
                                            if not line.startswith("data:"):
                                                continue
                                            try:
                                                ev = json.loads(line[5:].strip())
                                            except json.JSONDecodeError:
                                                continue
                                            if ev.get("event") == "delta":
                                                chunk_text = str(ev.get("delta") or "")
                                                if chunk_text:
                                                    await emitter(chunk_text)
                                            elif ev.get("event") == "done":
                                                res = dict(ev.get("result") or {})
                                            elif ev.get("event") == "error":
                                                raise RuntimeError(str(ev.get("error") or "Error"))
                                        reply = str(
                                            res.get("reply") or res.get("message") or ""
                                        ).strip()
                                        if reply:
                                            return reply
                                        st = (
                                            res.get("a2a_state")
                                            or res.get("status")
                                            or "completed"
                                        )
                                        return f"({target_agent_id} finished [{st}] with no text)"

                            async with httpx.AsyncClient(timeout=ask_timeout) as cli:
                                resp = await cli.post(
                                    f"{hub_url}/internal/mcp/master",
                                    json=req_payload,
                                    headers=hub_headers,
                                )
                                resp.raise_for_status()
                                res = resp.json().get("result", {})
                                reply = str(res.get("reply") or res.get("message") or "").strip()
                                if reply:
                                    return reply
                                state = res.get("a2a_state") or res.get("status") or "completed"
                                return f"({target_agent_id} finished [{state}] with no text reply)"

                        eff_ask = _hub_ask

                eff_manage_goals = None
                eff_list_active_goals = None
                if bundle.runtime_type == "master_graph" and hub_token and bundle.hub_url:
                    _g_hub = bundle.hub_url.rstrip("/")
                    _g_headers = {"Authorization": f"Bearer {hub_token}"}

                    async def _hub_list_active_goals() -> list[dict[str, Any]]:
                        import httpx

                        async with httpx.AsyncClient(timeout=5.0) as cli:
                            resp = await cli.get(
                                f"{_g_hub}/internal/goals/active", headers=_g_headers
                            )
                            if resp.status_code >= 400:
                                return []
                            return list(resp.json().get("items") or [])

                    async def _hub_manage_goals(args: dict[str, Any]) -> str:
                        import httpx

                        async with httpx.AsyncClient(timeout=10.0) as cli:
                            resp = await cli.post(
                                f"{_g_hub}/internal/goals/manage",
                                json=args,
                                headers=_g_headers,
                            )
                            resp.raise_for_status()
                            return str(resp.json().get("message") or "Goal updated.")

                    eff_list_active_goals = _hub_list_active_goals
                    eff_manage_goals = _hub_manage_goals

                state_box["graph"] = build_runtime_graph(
                    bundle=bundle,
                    model=model,
                    tools=tools,
                    checkpointer=checkpointer,
                    discover_agents=eff_discover,
                    ask_bot=eff_ask,
                    manage_goals=eff_manage_goals,
                    list_active_goals=eff_list_active_goals,
                )
            ready_event.set()
            hb_task: asyncio.Task[None] | None = None
            if hub_token and bundle.hub_url:
                import httpx

                hb_url = f"{bundle.hub_url.rstrip('/')}/internal/workers/heartbeat"
                hb_headers = {"Authorization": f"Bearer {hub_token}"}

                async def _heartbeat_loop() -> None:
                    # Brief initial delay so Hub registers our hub_token right after /health ready
                    await asyncio.sleep(2.0)
                    consec_unauth = 0
                    async with httpx.AsyncClient(timeout=5.0) as cli:
                        while True:
                            try:
                                resp = await cli.post(hb_url, headers=hb_headers)
                                if resp.status_code == 401:
                                    consec_unauth += 1
                                    if consec_unauth >= 3:
                                        logger.warning(
                                            "worker_orphaned_self_exit",
                                            agent_id=bundle.agent_id,
                                            consec_unauth=consec_unauth,
                                        )
                                        os.kill(os.getpid(), signal.SIGTERM)
                                        return
                                elif resp.status_code < 400:
                                    consec_unauth = 0
                            except httpx.HTTPError:
                                pass
                            await asyncio.sleep(15.0)

                hb_task = asyncio.create_task(_heartbeat_loop())
            try:
                yield
            finally:
                if hb_task is not None:
                    hb_task.cancel()
                    await asyncio.gather(hb_task, return_exceptions=True)
        except Exception as exc:
            state_box["error"] = exc
            ready_event.set()
            raise
        finally:
            if mcp_mgr is not None:
                await mcp_mgr.close()
            if saver_cm is not None:
                await saver_cm.__aexit__(None, None, None)

    app = FastAPI(title=f"alberto-worker-{bundle.agent_id}", lifespan=lifespan)

    @app.middleware("http")
    async def bearer_auth_middleware(request: Request, call_next: Any) -> Response:
        if request.url.path in _PUBLIC_PATHS:
            res: Response = await call_next(request)
            return res
        auth_header = request.headers.get("authorization", "")
        expected = f"Bearer {bearer_token}"
        if not hmac.compare_digest(auth_header, expected):
            return JSONResponse(
                status_code=401,
                content={"error": {"code": "UNAUTHORIZED", "message": "Invalid worker token"}},
            )
        res = await call_next(request)
        return res

    card = AgentCard(
        name=bundle.agent_name,
        description=bundle.summary or f"Alberto v2 {bundle.role} worker ({bundle.agent_id})",
        version="0.1.0",
        capabilities=AgentCapabilities(streaming=True),
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        skills=[
            AgentSkill(
                id=bundle.agent_id,
                name=bundle.agent_name,
                description=bundle.summary or f"{bundle.agent_name} skill",
                tags=[bundle.role],
            )
        ],
        supported_interfaces=[
            AgentInterface(
                url=f"http://{bundle.worker_host}:{bundle.worker_port}/",
                protocol_binding="JSONRPC",
                protocol_version="1.0",
            )
        ],
    )
    executor = ButlerAgentExecutor(
        bundle=bundle,
        get_graph=_get_graph,
        sessions=sessions,
        usage_ledger=usage_ledger,
        hub_token=hub_token,
    )
    app.state.butler_executor = executor
    handler = DefaultRequestHandler(
        agent_executor=executor,
        task_store=InMemoryTaskStore(),
        agent_card=card,
    )
    add_a2a_routes_to_fastapi(
        app,
        agent_card_routes=create_agent_card_routes(card),
        jsonrpc_routes=create_jsonrpc_routes(handler, rpc_url="/"),
    )

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "agent_id": bundle.agent_id,
            "runtime_type": bundle.runtime_type,
            "runtime_ready": ready_event.is_set() and state_box["error"] is None,
            "recovered_on_boot": state_box["recovered_on_boot"],
        }

    from alberto.harvest.worker_routes import build_harvest_worker_router

    app.include_router(build_harvest_worker_router(lambda: state_box.get("mcp_mgr")))

    @app.post("/internal/resume/{thread_id}")
    async def resume_checkpoint(thread_id: str, body: ResumeRequest) -> dict[str, Any]:
        graph = await _get_graph()
        cfg = {"configurable": {"thread_id": thread_id}}
        state_before = await graph.aget_state(cfg)
        if not getattr(state_before, "next", None):
            raise HTTPException(status_code=409, detail="No paused interrupt for thread")
        decision: dict[str, Any] = {"approved": body.approved}
        if body.tool_args_hash is not None:
            decision["tool_args_hash"] = body.tool_args_hash
        default_think = bundle.runtime_type == "master_graph"
        saved_think, saved_sub_think = executor.last_turn_thinking.get(
            thread_id, (default_think, False)
        )
        resume_think = saved_think if body.enable_thinking is None else bool(body.enable_thinking)
        resume_sub_think = (
            saved_sub_think
            if body.enable_subagent_thinking is None
            else bool(body.enable_subagent_thinking)
        )
        with (
            enable_thinking_context(resume_think),
            subagent_thinking_context(resume_sub_think),
        ):
            resumed = await graph.ainvoke(Command(resume=decision), config=cfg)
        reply = _extract_reply_text(resumed)
        await sessions.append_message(session_id=thread_id, role="assistant", content=reply)
        await sessions.set_session_status(thread_id, "completed")
        return {"thread_id": thread_id, "reply": reply}

    @app.get("/internal/sessions")
    async def list_sessions(limit: int = 25, user_id: str | None = None) -> dict[str, Any]:
        rows = await sessions.list_sessions(limit=limit, user_id=user_id)
        for row in rows:
            title = str(row.get("title") or "")
            if title.startswith("[Relevant Memory Context]") or title.startswith("[Speaker: "):
                cleaned = _strip_injected_memory_context(title)
                row["title"] = cleaned if cleaned != title else "Chat"
        return {"items": rows}

    @app.get("/internal/sessions/{session_id}/usage/latest")
    async def latest_turn_usage(session_id: str) -> dict[str, Any]:
        return {"session_id": session_id, "usage": executor.last_turn_usage.get(session_id)}

    @app.post("/internal/sessions/{session_id}/compact")
    async def compact_session_endpoint(
        session_id: str,
        body: CompactSessionRequest | None = None,
    ) -> dict[str, Any]:
        req = body or CompactSessionRequest()
        if req.viewer_user_id is not None:
            sess = await sessions.get_session(session_id)
            if sess is not None and str(sess.get("user_id") or "usr_primary") != req.viewer_user_id:
                raise HTTPException(status_code=403, detail="Session belongs to another user")
        return await executor.compact_session(
            session_id,
            force=req.force,
            keep_recent=req.keep_recent,
        )

    @app.get("/internal/sessions/{session_id}/messages")
    async def list_messages(
        session_id: str,
        after_id: str | None = None,
        limit: int = 50,
        viewer_user_id: str | None = None,
    ) -> dict[str, Any]:
        if viewer_user_id is not None:
            sess = await sessions.get_session(session_id)
            if sess is not None and str(sess.get("user_id") or "usr_primary") != viewer_user_id:
                raise HTTPException(status_code=403, detail="Session belongs to another user")
        items = await sessions.list_messages(session_id, after_id=after_id, limit=limit)
        for item in items:
            if item.get("role") == "user" and isinstance(item.get("content"), str):
                item["content"] = _strip_injected_memory_context(item["content"])
        return {"items": items}

    return app
