"""Prompt/skills/soul auditor (`meditate`) and snapshot-backed proposal applier.

Audits agent `prompt.md`, `skills.md`, and `soul.md` against accumulated
`learning_proposals` to detect contradictions, unstated recurring rules, and stale
instructions. Never modifies files autonomously — writes happen ONLY inside
`apply_proposal_edit()` after explicit owner approval, with a prior snapshot backup.
"""

from __future__ import annotations

import difflib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from alberto.agents.bots.soul.versioning import snapshot_soul_version
from alberto.core.bot_files import OOB_AGENT_DIRS, read_bot_prompt_files, resolve_bot_files_dir
from alberto.core.config import Settings
from alberto.core.fs import atomic_write_bytes, ensure_secure_dir
from alberto.core.logging import get_logger
from alberto.learning.llm import LLMInvoker, invoke_learning_llm, parse_json_payload
from alberto.stores import learning as store
from alberto.stores.registry import list_agents

logger = get_logger(__name__)

_TARGET_FILE_MAP = {
    "bot_prompt": "prompt.md",
    "bot_skills": "skills.md",
    "bot_soul": "soul.md",
}

_MEDITATE_SYSTEM_PROMPT = (
    "You are Alberto's Prompt & Skill Auditor (`meditate`). "
    "Compare an agent's current `prompt.md` and `skills.md` against pending user-feedback "
    "proposals. Identify:\n"
    "1. Contradictions between current instructions and repeated user corrections.\n"
    "2. Unstated rules supported by recurring feedback.\n"
    "3. Stale or redundant instructions that should be pruned.\n\n"
    "Return STRICT JSON only:\n"
    '{"suggestions": [{"target_kind": "bot_skills|bot_prompt|bot_soul", '
    '"title": "...", "summary": "...", "proposed_content": "<full updated markdown file>"}]}'
)


def _backup_prompt_file(settings: Settings, agent_id: str, filename: str, content: str) -> Path:
    root = (settings.data_dir / "souls_history" / "prompt_backups").resolve()
    target_dir = (root / agent_id).resolve()
    if root not in target_dir.parents:
        raise ValueError(f"Path traversal blocked for backup: {agent_id!r}")
    ensure_secure_dir(target_dir, mode=0o700)
    ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    stem = filename.replace(".", "_")
    backup_path = target_dir / f"{stem}_{ts}.md"
    atomic_write_bytes(backup_path, content.encode("utf-8"), mode=0o600)
    # Keep last 30 backups per file stem
    existing = sorted(target_dir.glob(f"{stem}_*.md"))
    if len(existing) > 30:
        for old in existing[:-30]:
            try:
                old.unlink()
            except OSError:
                pass
    return backup_path


def _make_unified_diff(filename: str, old_text: str, new_text: str) -> str:
    diff = difflib.unified_diff(
        old_text.splitlines(keepends=True),
        new_text.splitlines(keepends=True),
        fromfile=f"a/{filename}",
        tofile=f"b/{filename}",
    )
    return "".join(diff).strip()


def _extract_replacement_content(proposal: dict[str, Any], edited_content: str | None) -> str | None:
    if edited_content is not None and edited_content.strip():
        return edited_content.strip() + "\n"
    raw = str(proposal.get("proposed_diff") or "").strip()
    if not raw:
        return None
    # If proposed_diff holds full markdown (not a unified diff header), apply directly
    if raw.startswith("--- a/") or raw.startswith("@@"):
        return None
    return raw + "\n"


async def run_meditate(
    *,
    settings: Settings,
    agent_id: str | None = None,
    include_oob: bool = False,
    min_evidence: int = 2,
    llm_invoker: LLMInvoker | None = None,
) -> dict[str, Any]:
    """Audit agent prompt/skills/soul files against pending proposals and emit diff proposals."""
    auto_db = settings.control_db_path("automation")

    if agent_id:
        candidate_ids = [agent_id.strip()]
    else:
        rows = await list_agents(settings)
        candidate_ids = [
            str(r["id"])
            for r in rows
            if r.get("category") not in ("minion", "scout", "soul_planner")
            and (include_oob or str(r["id"]) not in OOB_AGENT_DIRS)
        ]

    audited = 0
    skipped = 0
    emitted: list[dict[str, Any]] = []
    errors: list[str] = []

    for aid in candidate_ids:
        pending = await store.list_proposals(
            auto_db,
            status="pending",
            target_id=aid,
            min_evidence=min_evidence,
            limit=20,
        )
        # Skip if no actionable reflect/ruminate evidence meets threshold (0 LLM calls!)
        evidence = [p for p in pending if p["source"] in ("reflect", "ruminate")]
        if not evidence:
            skipped += 1
            continue

        try:
            files = read_bot_prompt_files(aid, settings=settings)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{aid}: {exc}")
            continue

        prompt_md = str(files.get("prompt_md") or "")
        skills_md = str(files.get("skills_md") or "")
        soul_md = str(files.get("soul_md") or "")
        ev_block = "\n".join(
            f"- [{p['source']} x{p['evidence_count']}] {p['title']}: {p['summary']}"
            for p in evidence
        )
        user_prompt = (
            f"Agent: {aid}\n\n"
            f"Current prompt.md:\n```\n{prompt_md[:4000]}\n```\n\n"
            f"Current skills.md:\n```\n{skills_md[:4000]}\n```\n\n"
            f"Pending Feedback Evidence:\n{ev_block}\n\n"
            "Propose concise, surgical updates ONLY where clearly justified by the evidence."
        )
        audited += 1
        try:
            raw = await invoke_learning_llm(
                settings,
                _MEDITATE_SYSTEM_PROMPT,
                user_prompt,
                llm_invoker=llm_invoker,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("meditate_llm_failed", agent_id=aid, error=str(exc))
            errors.append(f"{aid}: {exc}")
            continue

        parsed = parse_json_payload(raw)
        suggestions = parsed.get("suggestions", []) if isinstance(parsed, dict) else []
        if not isinstance(suggestions, list):
            continue

        current_by_kind = {
            "bot_prompt": prompt_md,
            "bot_skills": skills_md,
            "bot_soul": soul_md,
        }
        for sug in suggestions[:3]:
            if not isinstance(sug, dict):
                continue
            tkind = str(sug.get("target_kind") or "bot_skills")
            if tkind not in _TARGET_FILE_MAP:
                tkind = "bot_skills"
            title = str(sug.get("title") or "").strip()
            summary = str(sug.get("summary") or "").strip()
            new_content = str(sug.get("proposed_content") or "").strip()
            if not title or not summary or not new_content:
                continue

            filename = _TARGET_FILE_MAP[tkind]
            old_content = current_by_kind.get(tkind, "")
            diff_text = _make_unified_diff(filename, old_content, new_content + "\n")
            if not diff_text:
                continue

            saved = await store.create_or_bump_proposal(
                auto_db,
                source="meditate",
                target_kind=tkind,
                target_id=aid,
                title=title,
                summary=summary,
                proposed_diff=new_content,
                evidence_count_delta=max(1, sum(p["evidence_count"] for p in evidence[:3])),
                evidence_quotes=[
                    q for p in evidence[:3] for q in (p.get("evidence_quotes") or [])[:2]
                ],
                scope=str(evidence[0].get("scope") or "household"),
                owner_user_id=evidence[0].get("owner_user_id"),
            )
            emitted.append({**saved, "unified_diff": diff_text})

    return {
        "ok": len(errors) == 0,
        "audited_agents": audited,
        "skipped_agents": skipped,
        "proposals_saved": len(emitted),
        "proposals": emitted,
        "errors": errors,
    }


def apply_proposal_edit(
    *,
    settings: Settings,
    proposal: dict[str, Any],
    edited_content: str | None = None,
) -> dict[str, Any]:
    """Snapshot the existing file and atomically apply an approved proposal update."""
    tkind = str(proposal.get("target_kind") or "")
    target_id = str(proposal.get("target_id") or "").strip()

    # Non-file proposals only record owner acknowledgment — never mutate code/graph silently
    if tkind in ("structural_gap", "memory_prune"):
        return {"applied_file": None, "backup": None, "note": "acknowledged"}

    if tkind not in _TARGET_FILE_MAP:
        raise ValueError(f"Unsupported target_kind for file apply: {tkind!r}")
    if not target_id:
        raise ValueError("target_id is required to apply a file proposal")

    new_text = _extract_replacement_content(proposal, edited_content)
    if not new_text:
        raise ValueError("No replacement content available; pass edited_content explicitly")

    filename = _TARGET_FILE_MAP[tkind]
    bdir = resolve_bot_files_dir(settings, target_id)
    if target_id not in OOB_AGENT_DIRS:
        ensure_secure_dir(bdir, mode=0o700)
    fpath = (bdir / filename).resolve()
    if bdir not in fpath.parents:
        raise ValueError(f"Path traversal blocked for {filename!r}")

    backup_ref: str | None = None
    if fpath.exists():
        old_text = fpath.read_text(encoding="utf-8")
        if tkind == "bot_soul":
            snap = snapshot_soul_version("agent", target_id, old_text, settings=settings)
            backup_ref = str(snap["version_id"])
        else:
            bpath = _backup_prompt_file(settings, target_id, filename, old_text)
            backup_ref = str(bpath.name)

    mode = 0o660 if target_id not in OOB_AGENT_DIRS else 0o644
    atomic_write_bytes(fpath, new_text.encode("utf-8"), mode=mode)
    return {"applied_file": str(fpath), "backup": backup_ref}
