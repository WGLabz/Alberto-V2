"""Shared pre-turn recall formatter with entity property cards, freshness tags & hit-rate KPI."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any


class RecallHitTracker:
    """In-memory counter tracking % of chat recall turns that surfaced harvested facts."""

    def __init__(self) -> None:
        self._total = 0
        self._harvest_hits = 0

    def record(self, *, had_harvest: bool) -> None:
        self._total += 1
        if had_harvest:
            self._harvest_hits += 1

    def snapshot(self) -> dict[str, Any]:
        rate = round(self._harvest_hits / self._total, 4) if self._total > 0 else 0.0
        return {
            "total_turns": self._total,
            "harvest_turns": self._harvest_hits,
            "hit_rate": rate,
        }


recall_hit_tracker = RecallHitTracker()


def _format_as_of(ts: str | None) -> str:
    if not ts:
        return ""
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(UTC)
        now = datetime.now(UTC)
        if dt.date() == now.date():
            return dt.strftime("%H:%M UTC")
        return dt.strftime("%Y-%m-%d")
    except ValueError:
        return ts[:16]


def _source_label(source_type: str | None, source_ref: str | None) -> str:
    ref = (source_ref or "").strip()
    if ref.startswith("integration:"):
        return ref[len("integration:") :]
    if ref.startswith("harvest:"):
        return ref[len("harvest:") :]
    if ref.startswith("harvest_"):
        return "harvest"
    if source_type == "harvest":
        return "harvest"
    return ""


def format_memory_context(
    hits: list[dict[str, Any]],
    *,
    graph: Any | None = None,
    stale_sources: set[str] | None = None,
    max_tokens: int = 400,
    max_hits: int = 5,
    max_props_per_card: int = 6,
) -> tuple[list[str], bool]:
    """Format recall hits into compact bullet lines + deduped 1-line entity property cards.

    Returns `(lines, had_harvest_hit)`. Respects `max_tokens` (~4 chars/token).
    """
    char_budget = max(200, int(max_tokens) * 4)
    used_chars = 0
    lines: list[str] = []
    seen_entities: set[str] = set()
    stale_set = stale_sources or set()
    had_harvest = False

    for h in hits[:max_hits]:
        text = str(h.get("statement") or h.get("text") or "").strip()
        if not text:
            continue

        src_type = str(h.get("source_type") or "")
        src_ref = str(h.get("source_ref") or "")
        ts = str(h.get("last_confirmed_at") or h.get("recorded_at") or "")
        lbl = _source_label(src_type, src_ref)
        if lbl:
            had_harvest = True
            as_of = _format_as_of(ts)
            is_stale = src_ref in stale_set or lbl in stale_set
            if as_of and is_stale:
                tag = f" [{lbl}, as of {as_of}, not refreshed]"
            elif as_of:
                tag = f" [{lbl}, as of {as_of}]"
            else:
                tag = f" [{lbl}]"
        else:
            tag = ""

        bullet = f"- {text}{tag}"
        if used_chars + len(bullet) > char_budget and lines:
            break
        lines.append(bullet)
        used_chars += len(bullet) + 1

        # Optional 1-line entity card from Entity.properties_json (deduped per entity)
        subj_id = str(h.get("subject_id") or "").strip()
        if graph is not None and subj_id and subj_id not in seen_entities:
            seen_entities.add(subj_id)
            card_info = None
            if hasattr(graph, "get_entity_card_info"):
                try:
                    card_info = graph.get_entity_card_info(subj_id)
                except Exception:  # noqa: BLE001
                    card_info = None
            if card_info is not None:
                props = card_info.get("properties") or {}
                if isinstance(props, dict) and props:
                    pairs = [f"{k}={v}" for k, v in list(props.items())[:max_props_per_card]]
                    card = (
                        f"  • {card_info['canonical_name']} ({card_info['entity_type']}): "
                        + ", ".join(pairs)
                    )
                    if used_chars + len(card) <= char_budget:
                        lines.append(card)
                        used_chars += len(card) + 1

    return lines, had_harvest
