"""Batch conversation history miner (`ruminate`).

Scans bounded recent turns from `data/bots/<id>/sessions.db` to surface recurring
user corrections, preferences, and structural gaps missed by single-turn extraction.
Enforces adult/child scope isolation and secret redaction before persisting proposals.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from alberto.agents.bots.memory.scrubber import SecretScrubber
from alberto.core.config import Settings
from alberto.core.logging import get_logger
from alberto.learning.llm import LLMInvoker, invoke_learning_llm, parse_json_payload
from alberto.stores import learning as store
from alberto.stores.registry import list_agents

logger = get_logger(__name__)

_MAX_PROPOSALS_PER_RUN = 5
_MAX_TURNS_PER_AGENT = 100

_RUMINATE_SYSTEM_PROMPT = (
    "You are Alberto's Conversation Historian (`ruminate`). "
    "Analyze past conversation turns to find ONLY recurring user corrections, explicit "
    "preferences about how an agent should behave, repeated frustrations, or structural gaps "
    "that single-turn extraction may have missed.\n\n"
    "Rules:\n"
    "1. Discard one-off requests, trivial chit-chat, and topics already listed under "
    "'Already Captured'.\n"
    "2. Prefer fewer high-signal findings (at most 5). If nothing recurs, return empty list.\n"
    "3. Include short verbatim user quotes (`evidence_quotes`) without secrets.\n"
    "4. Return STRICT JSON only:\n"
    '{"findings": [{"title": "...", "summary": "...", "target_kind": '
    '"bot_skills|bot_prompt|structural_gap", "frequency": 2, '
    '"evidence_quotes": [{"quote": "...", "session_id": "..."}]}]}'
)


def _scope_for_turn(turn: dict[str, Any]) -> tuple[str, str | None]:
    uid = turn.get("user_id")
    if uid and str(uid) != "usr_primary":
        return f"user:{uid}", str(uid)
    return "household", None


def _group_turns_by_scope(
    turns: list[dict[str, Any]],
) -> dict[tuple[str, str | None], list[dict[str, Any]]]:
    groups: dict[tuple[str, str | None], list[dict[str, Any]]] = {}
    for t in turns:
        key = _scope_for_turn(t)
        groups.setdefault(key, []).append(t)
    return groups


def _format_transcript(turns: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for t in turns[-_MAX_TURNS_PER_AGENT:]:
        sid = str(t.get("session_id") or "")
        role = str(t.get("role") or "user").upper()
        content = str(t.get("content") or "").replace("\n", " ").strip()[:400]
        if content:
            lines.append(f"[{sid}] {role}: {content}")
    return "\n".join(lines)


async def run_ruminate(
    *,
    settings: Settings,
    agent_id: str | None = None,
    days: int = 30,
    min_frequency: int = 2,
    since_iso: str | None = None,
    llm_invoker: LLMInvoker | None = None,
) -> dict[str, Any]:
    """Mine recent `sessions.db` histories and persist high-signal recurring proposals."""
    auto_db = settings.control_db_path("automation")
    cutoff = since_iso or (
        datetime.now(UTC) - timedelta(days=max(1, min(int(days), 180)))
    ).isoformat().replace("+00:00", "Z")
    scrubber = SecretScrubber()

    if agent_id:
        candidate_ids = [agent_id.strip()]
    else:
        rows = await list_agents(settings)
        candidate_ids = [
            str(r["id"])
            for r in rows
            if r.get("category") not in ("minion", "scout", "soul_planner")
        ]

    # Always include master if sessions.db exists
    if not agent_id and "master" not in candidate_ids:
        candidate_ids.insert(0, "master")

    scanned_agents = 0
    scanned_turns = 0
    created_or_bumped: list[dict[str, Any]] = []
    errors: list[str] = []

    for aid in candidate_ids:
        sessions_db = settings.data_dir / "bots" / aid / "sessions.db"
        if not sessions_db.is_file():
            continue
        turns = await store.read_recent_session_turns(
            sessions_db,
            since_iso=cutoff,
            max_turns=_MAX_TURNS_PER_AGENT,
        )
        if not turns:
            continue
        scanned_agents += 1
        scanned_turns += len(turns)

        for (scope, owner_uid), scope_turns in _group_turns_by_scope(turns).items():
            # Require enough turns in this scope to plausibly contain a recurring pattern
            user_turns = [t for t in scope_turns if t.get("role") == "user"]
            if len(user_turns) < max(1, min_frequency):
                continue

            existing = await store.list_proposals(
                auto_db,
                target_id=aid,
                scope=scope,
                limit=25,
            )
            already = "\n".join(
                f"- {p['title']} ({p['status']}, x{p['evidence_count']})" for p in existing
            )
            transcript = scrubber.scrub(_format_transcript(scope_turns)).scrubbed_text
            user_prompt = (
                f"Agent: {aid}\n"
                f"Minimum frequency threshold: {min_frequency}\n\n"
                f"Already Captured:\n{already or '(none)'}\n\n"
                f"Recent Conversation Turns:\n{transcript}"
            )
            try:
                raw = await invoke_learning_llm(
                    settings,
                    _RUMINATE_SYSTEM_PROMPT,
                    user_prompt,
                    llm_invoker=llm_invoker,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("ruminate_llm_failed", agent_id=aid, scope=scope, error=str(exc))
                errors.append(f"{aid}: {exc}")
                continue

            parsed = parse_json_payload(raw)
            findings = parsed.get("findings", []) if isinstance(parsed, dict) else []
            if not isinstance(findings, list):
                continue

            for item in findings[:_MAX_PROPOSALS_PER_RUN]:
                if not isinstance(item, dict):
                    continue
                try:
                    freq = int(item.get("frequency") or 1)
                except (TypeError, ValueError):
                    freq = 1
                if freq < min_frequency:
                    continue
                title_raw = str(item.get("title") or "").strip()
                summary_raw = str(item.get("summary") or "").strip()
                if not title_raw or not summary_raw:
                    continue
                title_s = scrubber.scrub(title_raw)
                summary_s = scrubber.scrub(summary_raw)
                if title_s.blocked_entirely or summary_s.blocked_entirely:
                    continue
                tkind = str(item.get("target_kind") or "bot_skills")
                if tkind not in ("bot_skills", "bot_prompt", "structural_gap"):
                    tkind = "bot_skills"

                quotes_out: list[dict[str, Any]] = []
                for q in item.get("evidence_quotes") or []:
                    if not isinstance(q, dict):
                        continue
                    qt = scrubber.scrub(str(q.get("quote") or "").strip())
                    if qt.scrubbed_text and not qt.blocked_entirely:
                        entry: dict[str, Any] = {"quote": qt.scrubbed_text[:240]}
                        if q.get("session_id"):
                            entry["session_id"] = str(q["session_id"])[:80]
                        quotes_out.append(entry)

                saved = await store.create_or_bump_proposal(
                    auto_db,
                    source="ruminate",
                    target_kind=tkind,
                    target_id=aid,
                    title=title_s.scrubbed_text,
                    summary=summary_s.scrubbed_text,
                    evidence_quotes=quotes_out,
                    evidence_count_delta=freq,
                    scope=scope,
                    owner_user_id=owner_uid,
                )
                created_or_bumped.append(saved)

    return {
        "ok": len(errors) == 0,
        "scanned_agents": scanned_agents,
        "scanned_turns": scanned_turns,
        "proposals_saved": len(created_or_bumped),
        "proposals": created_or_bumped,
        "errors": errors,
    }
