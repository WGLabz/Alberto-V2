"""Non-LLM Telegram Channel Adapter: chat_id allowlist, /<alias> routing & HMAC HITL (P2-05)."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import httpx

from alberto.core.logging import get_logger, register_secret_for_redaction

logger = get_logger(__name__)

ChatRouteFn = Callable[[str, str, str], Awaitable[str]]
ApprovalCallbackFn = Callable[[str, str, str], Awaitable[dict[str, Any]]]
TelegramUserResolver = Callable[[str], Awaitable[Any | None]]


class TelegramAuthError(PermissionError):
    """Raised on unauthorized chat_id or tampered inline approval callback signature."""


def sign_approval_callback(
    hmac_secret: str, *, approval_id: str, decision: str, tool_args_hash: str
) -> str:
    """Create HMAC-signed Telegram inline callback_data for Approve/Deny buttons."""
    short_hash = tool_args_hash[:16]
    body = f"apr:{approval_id}:{decision}:{short_hash}"
    sig = hmac.new(hmac_secret.encode("utf-8"), body.encode("utf-8"), hashlib.sha256).hexdigest()[
        :16
    ]
    return f"{body}:{sig}"


def verify_approval_callback(hmac_secret: str, callback_data: str) -> tuple[str, str, str]:
    """Verify HMAC-signed callback_data; returns (approval_id, decision, short_args_hash)."""
    parts = callback_data.split(":")
    if len(parts) != 5 or parts[0] != "apr":
        raise TelegramAuthError("Malformed Telegram approval callback_data")
    _, approval_id, decision, short_hash, supplied_sig = parts
    if decision not in ("approved", "denied"):
        raise TelegramAuthError(f"Invalid decision: {decision}")
    body = f"apr:{approval_id}:{decision}:{short_hash}"
    expected_sig = hmac.new(
        hmac_secret.encode("utf-8"), body.encode("utf-8"), hashlib.sha256
    ).hexdigest()[:16]
    if not hmac.compare_digest(supplied_sig, expected_sig):
        raise TelegramAuthError("Tampered Telegram callback signature")
    return approval_id, decision, short_hash


@dataclass(frozen=True)
class TelegramRouteTarget:
    agent_id: str
    message_text: str
    direct_child: bool


class TelegramAdapter:
    """Deterministic non-LLM Telegram adapter enforcing chat_id allowlist & /<alias> routing."""

    def __init__(
        self,
        *,
        allowed_chat_ids: set[int],
        alias_map: dict[str, str],
        hmac_secret: str,
        user_resolver: TelegramUserResolver | None = None,
    ) -> None:
        self._allowed_chat_ids = set(allowed_chat_ids)
        self._alias_map = {k.lower().lstrip("/"): v for k, v in alias_map.items()}
        self._hmac_secret = hmac_secret
        self._user_resolver = user_resolver

    async def _resolve_user(
        self, chat_id: int, from_user_id: str | int | None = None
    ) -> Any | None:
        if self._user_resolver is None:
            return None
        lookup = str(from_user_id if from_user_id is not None else chat_id)
        return await self._user_resolver(lookup)

    def parse_route(self, text: str) -> TelegramRouteTarget:
        """Route '/<alias> <msg>' directly to specialist (0 Master hops), else to 'master'."""
        stripped = text.strip()
        if stripped.startswith("/"):
            tokens = stripped.split(None, 1)
            alias = tokens[0][1:].lower()
            if alias in self._alias_map:
                rest = tokens[1].strip() if len(tokens) > 1 else ""
                return TelegramRouteTarget(
                    agent_id=self._alias_map[alias],
                    message_text=rest,
                    direct_child=True,
                )
        return TelegramRouteTarget(agent_id="master", message_text=stripped, direct_child=False)

    async def handle_text_message(
        self,
        *,
        chat_id: int,
        text: str,
        route_fn: ChatRouteFn,
        from_user_id: str | int | None = None,
    ) -> dict[str, Any]:
        resolved_user = await self._resolve_user(chat_id, from_user_id)
        if chat_id not in self._allowed_chat_ids and resolved_user is None:
            raise TelegramAuthError(f"Unauthorized Telegram chat_id: {chat_id}")
        target = self.parse_route(text)
        session_key = (
            f"tg_{resolved_user.id}_{chat_id}" if resolved_user is not None else f"tg_{chat_id}"
        )
        reply = await route_fn(target.agent_id, target.message_text, session_key)
        return {
            "chat_id": chat_id,
            "user_id": str(resolved_user.id) if resolved_user is not None else "usr_primary",
            "role": str(resolved_user.role) if resolved_user is not None else "owner",
            "agent_id": target.agent_id,
            "direct_child": target.direct_child,
            "reply": reply,
        }

    async def handle_callback_query(
        self,
        *,
        chat_id: int,
        callback_data: str,
        approval_fn: ApprovalCallbackFn,
        from_user_id: str | int | None = None,
    ) -> dict[str, Any]:
        resolved_user = await self._resolve_user(chat_id, from_user_id)
        if chat_id not in self._allowed_chat_ids and resolved_user is None:
            raise TelegramAuthError(f"Unauthorized Telegram chat_id: {chat_id}")
        if resolved_user is not None and getattr(resolved_user, "role", None) == "child":
            raise TelegramAuthError("Child accounts cannot resolve HITL approvals")
        approval_id, decision, short_hash = verify_approval_callback(
            self._hmac_secret, callback_data
        )
        return await approval_fn(approval_id, decision, short_hash)


class TelegramPollingRunner:
    """Async Telegram Bot API long-polling loop wired to Hub chat & HITL approvals."""

    def __init__(
        self,
        *,
        bot_token: str,
        adapter: TelegramAdapter,
        route_fn: ChatRouteFn,
        approval_fn: ApprovalCallbackFn,
        poll_timeout_sec: int = 25,
        api_base_url: str = "https://api.telegram.org",
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._bot_token = bot_token.strip()
        register_secret_for_redaction(self._bot_token)
        self._adapter = adapter
        self._route_fn = route_fn
        self._approval_fn = approval_fn
        self._poll_timeout_sec = poll_timeout_sec
        self._api_root = f"{api_base_url.rstrip('/')}/bot{self._bot_token}"
        self._http_client = http_client
        self._offset = 0
        self._task: asyncio.Task[None] | None = None
        self._running = False

    def start(self) -> None:
        if self._running or not self._bot_token:
            return
        self._running = True
        self._task = asyncio.create_task(self._poll_loop())

    async def stop(self) -> None:
        self._running = False
        if self._task is not None and not self._task.done():
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        self._task = None

    async def _post_api(self, method: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"{self._api_root}/{method}"
        if self._http_client is not None:
            resp = await self._http_client.post(url, json=payload)
        else:
            async with httpx.AsyncClient(timeout=float(self._poll_timeout_sec + 10)) as cli:
                resp = await cli.post(url, json=payload)
        resp.raise_for_status()
        data = resp.json()
        return dict(data) if isinstance(data, dict) else {}

    async def process_update(self, update: dict[str, Any]) -> dict[str, Any] | None:
        """Process a single Telegram update (message or callback_query)."""
        if "message" in update and isinstance(update["message"], dict):
            msg = update["message"]
            text = str(msg.get("text") or "").strip()
            chat = msg.get("chat") or {}
            sender = msg.get("from") or {}
            chat_id = chat.get("id")
            if not text or chat_id is None:
                return None
            from_uid = sender.get("id")
            try:
                res = await self._adapter.handle_text_message(
                    chat_id=int(chat_id),
                    from_user_id=from_uid,
                    text=text,
                    route_fn=self._route_fn,
                )
                reply = str(res.get("reply") or "").strip() or "(no response)"
                await self._post_api("sendMessage", {"chat_id": int(chat_id), "text": reply[:4000]})
                return res
            except TelegramAuthError as exc:
                logger.warning("telegram_message_rejected", reason=str(exc))
                return {"rejected": True, "reason": str(exc)}
            except Exception as exc:  # noqa: BLE001
                logger.warning("telegram_message_failed", error=type(exc).__name__)
                with contextlib.suppress(Exception):
                    await self._post_api(
                        "sendMessage",
                        {"chat_id": int(chat_id), "text": "Sorry, I hit an error handling that."},
                    )
                return {"error": type(exc).__name__}

        if "callback_query" in update and isinstance(update["callback_query"], dict):
            cb = update["callback_query"]
            cb_id = str(cb.get("id") or "")
            cb_data = str(cb.get("data") or "")
            sender = cb.get("from") or {}
            msg = cb.get("message") or {}
            chat_id = (msg.get("chat") or {}).get("id") or sender.get("id")
            if chat_id is None or not cb_data:
                return None
            try:
                res = await self._adapter.handle_callback_query(
                    chat_id=int(chat_id),
                    from_user_id=sender.get("id"),
                    callback_data=cb_data,
                    approval_fn=self._approval_fn,
                )
                if cb_id:
                    await self._post_api(
                        "answerCallbackQuery",
                        {
                            "callback_query_id": cb_id,
                            "text": f"Decision recorded: {res.get('status', 'ok')}",
                        },
                    )
                return res
            except TelegramAuthError as exc:
                if cb_id:
                    with contextlib.suppress(Exception):
                        await self._post_api(
                            "answerCallbackQuery",
                            {
                                "callback_query_id": cb_id,
                                "text": str(exc)[:180],
                                "show_alert": True,
                            },
                        )
                return {"rejected": True, "reason": str(exc)}
        return None

    async def poll_once(self) -> list[dict[str, Any]]:
        """Execute a single getUpdates poll and process all returned updates."""
        data = await self._post_api(
            "getUpdates",
            {
                "offset": self._offset,
                "timeout": self._poll_timeout_sec,
                "allowed_updates": ["message", "callback_query"],
            },
        )
        updates = data.get("result") or []
        outcomes: list[dict[str, Any]] = []
        for upd in updates:
            if not isinstance(upd, dict):
                continue
            uid = upd.get("update_id")
            if isinstance(uid, int) and uid >= self._offset:
                self._offset = uid + 1
            out = await self.process_update(upd)
            if out is not None:
                outcomes.append(out)
        return outcomes

    async def _poll_loop(self) -> None:
        logger.info("telegram_polling_started")
        while self._running:
            try:
                await self.poll_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning("telegram_poll_error", error=type(exc).__name__)
                await asyncio.sleep(3.0)
