"""Non-LLM Telegram Channel Adapter: chat_id allowlist, /<alias> routing & HMAC HITL (P2-05)."""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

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
