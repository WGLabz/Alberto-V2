"""Deterministic GraphRepository writer with cross-integration alias fusion & user locks.

Writes harvested scalar attributes ONLY into `Entity.properties_json` (validated through
`harvest/schemas.py`) and relationships ONLY as `Fact` edges — zero duplicate `PROP_*` facts
and zero LLM hops.
"""

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any

from alberto.agents.bots.memory.graph import GraphRepository, compute_fact_fingerprint
from alberto.agents.bots.memory.ops_db import (
    ensure_entity_type_registered,
    ensure_predicate_registered,
    is_tombstoned,
)
from alberto.core.config import Settings
from alberto.harvest.providers.base import HarvestEntity, ProviderHarvestResult
from alberto.harvest.recall_format import format_entity_vector_card
from alberto.harvest.schemas import normalize_entity_properties, slugify

# Priority order for resolving existing entities across integrations
_ALIAS_PRIORITY: tuple[str, ...] = (
    "mac",
    "ip",
    "email",
    "ha_device",
    "iploom_device",
    "gcal_event",
    "gdrive_file",
    "gh_repo",
    "notion_page",
    "invento_box",
    "invento_project",
    "wealthfam_id",
    "integration_id",
)


@dataclass
class WriteOutcome:
    entities_saved: int = 0
    facts_saved: int = 0
    conflicts: list[dict[str, Any]] = field(default_factory=list)
    key_to_entity_id: dict[str, str] = field(default_factory=dict)


class HarvestWriter:
    """Persist ProviderHarvestResult deterministically into GraphRepository."""

    def __init__(
        self,
        *,
        settings: Settings,
        graph: GraphRepository,
        vector: Any | None = None,
    ) -> None:
        self._settings = settings
        self._graph = graph
        self._vector = vector

    def _resolve_existing_entity_id(
        self,
        ent: HarvestEntity,
        *,
        scope: str,
        owner_id: str,
    ) -> str | None:
        # 1. Strong alias lookup (cross-integration fusion: MAC, IP, email, provider IDs)
        ordered_kinds = list(_ALIAS_PRIORITY) + [
            k for k in ent.aliases if k not in _ALIAS_PRIORITY
        ]
        for kind in ordered_kinds:
            val = ent.aliases.get(kind)
            if not val:
                continue
            for sc, oid in ((scope, owner_id), ("global", "system")):
                found = self._graph.find_entity_by_alias(kind, val, scope=sc, owner_id=oid)
                if found:
                    return found

        # 2. Exact normalized_key lookup (type + canonical_name)
        norm_key = f"{ent.entity_type.lower()}:{'-'.join(ent.canonical_name.lower().split())}"
        for sc, oid in ((scope, owner_id), ("global", "system")):
            row = self._graph.find_entity_by_normalized_key(norm_key, scope=sc, owner_id=oid)
            if row is not None:
                return str(row["id"])
        return None

    async def write_result(
        self,
        result: ProviderHarvestResult,
        *,
        agent_id: str,
        scope: str,
        owner_id: str,
        builtin_keys: dict[str, str] | None = None,
    ) -> WriteOutcome:
        outcome = WriteOutcome(key_to_entity_id=dict(builtin_keys or {}))
        source_tag = f"integration:{agent_id}"

        for ent in result.entities:
            clean_props = normalize_entity_properties(ent.entity_type, ent.properties)
            etype = await ensure_entity_type_registered(self._settings, ent.entity_type)
            existing_eid = outcome.key_to_entity_id.get(ent.key) or (
                self._resolve_existing_entity_id(ent, scope=scope, owner_id=owner_id)
            )
            eid = existing_eid or f"{slugify(ent.entity_type)}_{slugify(ent.canonical_name)}"
            if await is_tombstoned(self._settings, target_id=eid):
                continue

            conflicts_out: list[dict[str, Any]] = []
            saved_eid = await self._graph.upsert_entity(
                entity_type=etype,
                canonical_name=ent.canonical_name,
                scope=scope,
                owner_id=owner_id,
                entity_id=eid,
                summary=ent.summary,
                properties=clean_props,
                origin="harvest",
                source=source_tag,
                conflicts_out=conflicts_out,
            )
            outcome.key_to_entity_id[ent.key] = saved_eid
            outcome.entities_saved += 1
            outcome.conflicts.extend(conflicts_out)

            if self._vector is not None and (clean_props or ent.summary):
                card_text = format_entity_vector_card(
                    entity_type=etype,
                    canonical_name=ent.canonical_name,
                    summary=ent.summary,
                    properties=clean_props,
                )
                with suppress(Exception):
                    await self._vector.upsert(
                        vec_id=f"vec_{saved_eid}",
                        source_id=saved_eid,
                        source_kind="entity",
                        scope_key=f"{scope}:{owner_id}",
                        document_text=card_text,
                        metadata={
                            "entity_id": saved_eid,
                            "entity_type": etype,
                            "source_tier": 2,
                            "source_type": "harvest",
                            "source_ref": source_tag,
                        },
                    )

            # Register all strong aliases + item provenance alias for midnight reverse-vetting
            for kind, val in ent.aliases.items():
                if val:
                    self._graph.add_alias(
                        entity_id=saved_eid,
                        kind=kind,
                        value=val,
                        scope=scope,
                        owner_id=owner_id,
                    )
            if ent.item_key:
                self._graph.add_alias(
                    entity_id=saved_eid,
                    kind=f"item:{agent_id}",
                    value=ent.item_key,
                    scope=scope,
                    owner_id=owner_id,
                )

        # Persist deterministic relationship edges (Facts)
        for edge in result.edges:
            subj_id = outcome.key_to_entity_id.get(edge.source_key)
            obj_id = outcome.key_to_entity_id.get(edge.target_key)
            if not subj_id or not obj_id or subj_id == obj_id:
                continue
            pred = await ensure_predicate_registered(self._settings, edge.predicate.upper())
            fp = compute_fact_fingerprint(
                scope=scope,
                owner_id=owner_id,
                subject_id=subj_id,
                predicate=pred,
                object_id=obj_id,
                value_json="",
                statement=edge.statement,
            )
            if await is_tombstoned(self._settings, content_fingerprint=fp):
                continue
            fres = await self._graph.upsert_fact(
                predicate=pred,
                subject_id=subj_id,
                object_id=obj_id,
                statement=edge.statement,
                scope=scope,
                owner_id=owner_id,
                source_tier=2,
                source_type="harvest",
                origin="harvest",
                source=source_tag,
            )
            if fres.status == "locked_conflict":
                outcome.conflicts.append(
                    fres.locked_conflict
                    or {
                        "entity_id": subj_id,
                        "predicate": pred,
                        "statement": edge.statement,
                        "reason": "user_locked",
                    }
                )
            elif fres.status in ("active", "created", "updated", "superseded"):
                outcome.facts_saved += 1
                if self._vector is not None and fres.fact_id:
                    with suppress(Exception):
                        await self._vector.upsert(
                            vec_id=f"vec_{fres.fact_id}",
                            source_id=fres.fact_id,
                            source_kind="fact",
                            scope_key=f"{scope}:{owner_id}",
                            document_text=edge.statement,
                            metadata={
                                "subject_id": subj_id,
                                "object_id": obj_id,
                                "predicate": pred,
                                "source_type": "harvest",
                            },
                        )

        return outcome
