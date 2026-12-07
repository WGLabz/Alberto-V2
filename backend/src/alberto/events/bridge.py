"""Deterministic Event Bridge with signed webhooks, debounce & quiet-hours suppression (P2-04)."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from alberto.core.config import Settings, get_settings
from alberto.core.db import open_sqlite

NotifyFn = Callable[[dict[str, Any], dict[str, Any]], Awaitable[None]]
DispatchAgentFn = Callable[[str, str], Awaitable[str]]


def verify_webhook_signature(secret: str, payload: bytes, signature_hex: str) -> bool:
    """Constant-time HMAC-SHA256 webhook signature check."""
    expected = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    supplied = signature_hex.removeprefix("sha256=").strip()
    return hmac.compare_digest(expected, supplied)


def _in_quiet_hours(quiet_hours: dict[str, Any] | None, current_hour: int) -> bool:
    if not quiet_hours:
        return False
    start = int(quiet_hours.get("start_hour", -1))
    end = int(quiet_hours.get("end_hour", -1))
    if start < 0 or end < 0:
        return False
    if start < end:
        return start <= current_hour < end
    return current_hour >= start or current_hour < end


def _matches_rule(match_spec: dict[str, Any], event_payload: dict[str, Any]) -> bool:
    return all(event_payload.get(k) == v for k, v in match_spec.items())


class EventBridge:
    """Evaluates event_rules deterministically with debounce and quiet-hours suppression."""

    def __init__(self, automation_db: Path) -> None:
        self._db = automation_db
        self._last_fired: dict[str, float] = {}

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> EventBridge:
        cfg = settings or get_settings()
        return cls(cfg.control_db_path("automation"))

    async def process_event(
        self,
        *,
        source: str,
        payload: dict[str, Any],
        notify_fn: NotifyFn | None = None,
        dispatch_agent_fn: DispatchAgentFn | None = None,
        now_monotonic: float | None = None,
        now_utc: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """Evaluate all enabled rules for source and return dispatched/suppressed outcomes."""
        now_m = now_monotonic if now_monotonic is not None else time.monotonic()
        now_dt = now_utc or datetime.now(UTC)

        async with open_sqlite(self._db) as conn:
            async with conn.execute(
                "SELECT * FROM event_rules WHERE source = ? AND enabled = 1", (source,)
            ) as cur:
                rules = [dict(r) for r in await cur.fetchall()]

        outcomes: list[dict[str, Any]] = []
        for rule in rules:
            match_spec = json.loads(str(rule["match_json"] or "{}"))
            if not _matches_rule(match_spec, payload):
                continue

            rule_id = str(rule["id"])
            debounce_sec = int(rule["debounce_sec"] or 0)
            last_t = self._last_fired.get(rule_id)
            if last_t is not None and (now_m - last_t) < debounce_sec:
                outcomes.append({"rule_id": rule_id, "outcome": "debounced"})
                continue

            quiet = (
                json.loads(str(rule["quiet_hours_json"]))
                if rule.get("quiet_hours_json")
                else None
            )
            if _in_quiet_hours(quiet, now_dt.hour):
                outcomes.append({"rule_id": rule_id, "outcome": "quiet_hours_suppressed"})
                continue

            self._last_fired[rule_id] = now_m
            if rule["action_mode"] == "deterministic_notify":
                if notify_fn is not None:
                    await notify_fn(rule, payload)
                outcomes.append({"rule_id": rule_id, "outcome": "notified"})
            else:
                target = str(rule.get("target_agent_id") or "master")
                prompt = str(rule.get("prompt_template") or json.dumps(payload))
                if dispatch_agent_fn is not None:
                    await dispatch_agent_fn(target, prompt)
                outcomes.append({"rule_id": rule_id, "outcome": "dispatched", "target": target})
        return outcomes
