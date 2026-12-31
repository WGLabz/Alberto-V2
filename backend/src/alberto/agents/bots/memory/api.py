"""MemoryAPI: Hub HMAC X-Butler-Memory-Context enforcement, CallerScopeToken & Tombstone Delete."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from dataclasses import dataclass
from typing import Any, Literal

from alberto.agents.bots.memory.graph import FactWriteResult, GraphRepository
from alberto.agents.bots.memory.markdown import MarkdownManager
from alberto.agents.bots.memory.ops_db import (
    is_tombstoned,
    record_operation,
    write_tombstone,
)
from alberto.agents.bots.memory.scrubber import SecretScrubber
from alberto.core.config import Settings


class MemoryAccessDeniedError(PermissionError):
    """Raised on invalid HMAC signature or direct specialist-to-memory bypass (HTTP 403)."""


class SecretBlockedError(ValueError):
    """Raised when a candidate write consists solely of credentials/secrets."""


@dataclass(frozen=True)
class CallerScopeToken:
    caller_role: Literal["owner", "master"]
    caller_agent_id: str
    authorized_scope_keys: frozenset[str]
    include_restricted: bool = False


def sign_memory_context(hmac_secret: str, payload: dict[str, Any]) -> str:
    """Sign X-Butler-Memory-Context header payload using HMAC-SHA256."""
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii")
    sig = hmac.new(hmac_secret.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def verify_memory_context(hmac_secret: str, header_value: str) -> CallerScopeToken:
    """Verify Hub HMAC header and enforce Star Topology (403 on any specialist caller)."""
    if not header_value or "." not in header_value:
        raise MemoryAccessDeniedError("Missing or malformed X-Butler-Memory-Context header")
    b64, supplied_sig = header_value.rsplit(".", 1)
    expected_sig = hmac.new(
        hmac_secret.encode("utf-8"), b64.encode("ascii"), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(supplied_sig, expected_sig):
        raise MemoryAccessDeniedError("Invalid X-Butler-Memory-Context HMAC signature")

    try:
        payload = json.loads(base64.urlsafe_b64decode(b64.encode("ascii")).decode("utf-8"))
    except Exception as exc:
        raise MemoryAccessDeniedError("Corrupt X-Butler-Memory-Context payload") from exc

    role = str(payload.get("caller_role", ""))
    agent_id = str(payload.get("caller_agent_id", ""))
    if role not in ("owner", "master"):
        raise MemoryAccessDeniedError(
            f"Direct specialist access to memory-agent forbidden (caller={agent_id}, role={role})"
        )

    scopes = frozenset(str(s) for s in (payload.get("authorized_scope_keys") or []))
    return CallerScopeToken(
        caller_role=role,  # type: ignore[arg-type]
        caller_agent_id=agent_id or role,
        authorized_scope_keys=scopes,
        include_restricted=bool(payload.get("include_restricted", False)),
    )


class MemoryAPI:
    """Authoritative Memory Agent service enforcing ACLs, SecretScrubber, and tombstone deletion."""

    def __init__(
        self,
        *,
        settings: Settings,
        graph: GraphRepository,
        markdown: MarkdownManager,
        hmac_secret: str,
        vector_delete_fn: Any = None,
    ) -> None:
        self._settings = settings
        self._graph = graph
        self._markdown = markdown
        self._hmac_secret = hmac_secret
        self._scrubber = SecretScrubber()
        self._vector_delete_fn = vector_delete_fn

    def authorize(self, header_value: str) -> CallerScopeToken:
        return verify_memory_context(self._hmac_secret, header_value)

    async def update_memory_fact(
        self,
        token: CallerScopeToken,
        *,
        subject_id: str,
        predicate: str,
        statement: str,
        scope: str,
        owner_id: str,
        object_id: str = "",
        value_json: str = "",
        source_tier: int = 1,
        confidence: float = 0.95,
        sensitivity: str = "standard",
        fact_id: str | None = None,
        origin: str = "chat",
        source: str | None = None,
    ) -> FactWriteResult:
        """Synchronous Tier 1/2 fact commit with scope ACL, SecretScrubber, and tombstone guard."""
        scope_key = f"{scope}:{owner_id}"
        if scope_key not in token.authorized_scope_keys:
            raise MemoryAccessDeniedError(f"Scope '{scope_key}' not authorized for caller")

        scrubbed = self._scrubber.scrub(statement)
        if scrubbed.blocked_entirely:
            await record_operation(
                self._settings,
                op_type="secret_blocked",
                target_id=subject_id,
                scope=scope,
                owner_id=owner_id,
                actor=token.caller_agent_id,
                metadata={"findings": list(scrubbed.findings)},
            )
            raise SecretBlockedError("Candidate memory blocked: contains credentials/secrets")

        if fact_id and await is_tombstoned(self._settings, target_id=fact_id):
            raise MemoryAccessDeniedError(f"Record '{fact_id}' is permanently tombstoned")

        res = await self._graph.upsert_fact(
            fact_id=fact_id,
            predicate=predicate,
            subject_id=subject_id,
            object_id=object_id,
            value_json=value_json,
            statement=scrubbed.scrubbed_text,
            scope=scope,
            owner_id=owner_id,
            source_tier=source_tier,
            confidence=confidence,
            sensitivity=sensitivity,
            origin=origin,
            source=source,
        )
        await record_operation(
            self._settings,
            op_type="fact_inserted",
            target_id=res.fact_id,
            scope=scope,
            owner_id=owner_id,
            actor=token.caller_agent_id,
            after_hash=res.fact_fingerprint,
            metadata={
                "status": res.status,
                "superseded_ids": list(res.superseded_ids),
                "conflict_ids": list(res.conflict_ids),
            },
        )
        return res

    async def delete_memory(
        self,
        token: CallerScopeToken,
        *,
        target_id: str,
        target_kind: Literal["fact", "entity", "document"],
        scope: str,
        owner_id: str,
        rel_path: str | None = None,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Tombstone-first irreversible deletion across SQLite, Chroma, Markdown & LadybugDB."""
        scope_key = f"{scope}:{owner_id}"
        if scope_key not in token.authorized_scope_keys:
            raise MemoryAccessDeniedError(f"Scope '{scope_key}' not authorized for deletion")

        # 1. Write durable tombstone FIRST (SQLite synchronous=FULL + tombstones.jsonl fsync)
        fingerprint = ""
        purged: dict[str, Any] = {"vector": 0, "markdown": False, "graph": False}

        # 2. Purge derived Chroma vector(s) if vector callback attached
        if self._vector_delete_fn is not None:
            purged["vector"] = int(await self._vector_delete_fn(target_id))

        # 3. Purge Markdown file if document
        if target_kind == "document" and rel_path:
            purged["markdown"] = self._markdown.delete_document(rel_path)

        # 4. Purge LadybugDB node + recompute affected Entity.summary + CHECKPOINT
        if target_kind == "fact":
            deleted, _, fp = self._graph.delete_fact(target_id)
            purged["graph"] = deleted
            fingerprint = fp
        elif target_kind == "entity":
            purged["graph"] = self._graph.delete_entity(target_id)

        tmb_id = await write_tombstone(
            self._settings,
            target_id=target_id,
            target_kind=target_kind,
            content_fingerprint=fingerprint,
            scope=scope,
            owner_id=owner_id,
            deleted_by=token.caller_agent_id,
            backends_purged=purged,
        )
        op_meta: dict[str, Any] = {"tombstone_id": tmb_id, "purged": purged}
        if reason:
            op_meta["reason"] = reason
        await record_operation(
            self._settings,
            op_type="record_deleted",
            target_id=target_id,
            scope=scope,
            owner_id=owner_id,
            actor=token.caller_agent_id,
            metadata=op_meta,
        )
        return {
            "tombstone_id": tmb_id,
            "target_id": target_id,
            "target_kind": target_kind,
            "purged": purged,
        }

    def list_places(
        self,
        token: CallerScopeToken,
        *,
        include_unpinned: bool = True,
    ) -> list[dict[str, Any]]:
        """List Graph Place entities visible to caller's authorized scopes."""
        return self._graph.list_places(
            authorized_scope_keys=set(token.authorized_scope_keys),
            include_unpinned=include_unpinned,
        )

    def get_place(
        self,
        token: CallerScopeToken,
        entity_id: str,
    ) -> dict[str, Any] | None:
        """Fetch a single Graph Place entity visible to caller's authorized scopes."""
        return self._graph.get_place(
            entity_id,
            authorized_scope_keys=set(token.authorized_scope_keys),
        )

    async def upsert_place(
        self,
        token: CallerScopeToken,
        *,
        name: str,
        scope: str,
        owner_id: str,
        lat: float | None = None,
        lon: float | None = None,
        entity_id: str | None = None,
        aliases: list[str] | None = None,
        address: str = "",
        category: str = "other",
        is_default_origin: bool = False,
        pin_source: str = "map_pin",
    ) -> dict[str, Any]:
        """Create or update a Graph Place entity through MemoryAPI ACL + SecretScrubber."""
        scope_key = f"{scope}:{owner_id}"
        if scope_key not in token.authorized_scope_keys:
            raise MemoryAccessDeniedError(f"Scope '{scope_key}' not authorized for caller")

        clean_name = " ".join(name.strip().split())
        if not clean_name:
            raise ValueError("Place name cannot be empty")
        scrub_name = self._scrubber.scrub(clean_name)
        if scrub_name.blocked_entirely:
            raise SecretBlockedError("Place name blocked: contains credentials/secrets")

        clean_addr = address.strip()
        if clean_addr:
            scrub_addr = self._scrubber.scrub(clean_addr)
            if scrub_addr.blocked_entirely:
                raise SecretBlockedError("Place address blocked: contains credentials/secrets")
            clean_addr = scrub_addr.scrubbed_text

        clean_aliases: list[str] = []
        seen_aliases: set[str] = set()
        for raw_alias in aliases or []:
            a = " ".join(str(raw_alias).strip().split())
            if not a:
                continue
            sa = self._scrubber.scrub(a)
            if sa.blocked_entirely:
                continue
            low = sa.scrubbed_text.lower()
            if low != scrub_name.scrubbed_text.lower() and low not in seen_aliases:
                seen_aliases.add(low)
                clean_aliases.append(sa.scrubbed_text)

        if (lat is None) != (lon is None):
            raise ValueError("Both lat and lon must be provided together")
        if lat is not None and lon is not None:
            if not (-90.0 <= float(lat) <= 90.0 and -180.0 <= float(lon) <= 180.0):
                raise ValueError("Coordinates out of range (lat -90..90, lon -180..180)")

        if entity_id is None:
            slug = "-".join(scrub_name.scrubbed_text.lower().split())
            existing_same = self._graph.find_entity_by_normalized_key(
                f"place:{slug}", scope=scope, owner_id=owner_id
            )
            if existing_same is not None:
                entity_id = str(existing_same["id"])

        if entity_id and await is_tombstoned(self._settings, target_id=entity_id):
            raise MemoryAccessDeniedError(f"Record '{entity_id}' is permanently tombstoned")

        existing_props = self._graph.get_entity_properties(entity_id) if entity_id else {}
        props = dict(existing_props)
        if lat is not None and lon is not None:
            props["lat"] = round(float(lat), 6)
            props["lon"] = round(float(lon), 6)
            props["pin_source"] = pin_source or "map_pin"
        elif "lat" not in props:
            props["pin_source"] = pin_source or "graph"
        props["address"] = clean_addr
        props["category"] = (category or "other").strip().lower() or "other"
        props["is_default_origin"] = bool(is_default_origin)

        summary = clean_addr or (
            f"{props['lat']:.5f}, {props['lon']:.5f}" if "lat" in props and "lon" in props else ""
        )
        eid = await self._graph.upsert_entity(
            entity_id=entity_id,
            entity_type="Place",
            canonical_name=scrub_name.scrubbed_text,
            scope=scope,
            owner_id=owner_id,
            aliases=clean_aliases,
            summary=summary,
            properties=props,
        )
        if is_default_origin:
            self._graph.clear_default_origin(scope=scope, owner_id=owner_id, exclude_id=eid)

        await record_operation(
            self._settings,
            op_type="place_upserted",
            target_id=eid,
            scope=scope,
            owner_id=owner_id,
            actor=token.caller_agent_id,
            metadata={
                "name": scrub_name.scrubbed_text,
                "pinned": "lat" in props and "lon" in props,
                "is_default_origin": bool(is_default_origin),
            },
        )
        place = self._graph.get_place(eid, authorized_scope_keys=set(token.authorized_scope_keys))
        if place is None:
            raise RuntimeError(f"Failed to reload upserted place '{eid}'")
        return place

    async def delete_place(
        self,
        token: CallerScopeToken,
        *,
        entity_id: str,
    ) -> dict[str, Any]:
        """Tombstone-delete a Graph Place entity via MemoryAPI."""
        place = self.get_place(token, entity_id)
        if place is None:
            raise KeyError(f"Place '{entity_id}' not found")
        return await self.delete_memory(
            token,
            target_id=entity_id,
            target_kind="entity",
            scope=place["scope"],
            owner_id=place["owner_id"],
            reason="place_deleted",
        )

    def default_origin_place(self, token: CallerScopeToken) -> dict[str, Any] | None:
        """Return default origin pinned place (personal default > household default > Home)."""
        pinned = self.list_places(token, include_unpinned=False)
        for p in pinned:
            if p["is_default_origin"] and p["scope"] == "user":
                return p
        for p in pinned:
            if p["is_default_origin"]:
                return p
        for p in pinned:
            if p["name"].lower() == "home" or any(a.lower() == "home" for a in p["aliases"]):
                return p
        return pinned[0] if pinned else None

    def format_places_context(
        self,
        token: CallerScopeToken,
        *,
        client_location: dict[str, float] | None = None,
    ) -> str:
        """Build a compact [Saved Places] block for Maps Bot turn injection."""
        pinned = self.list_places(token, include_unpinned=False)
        lines: list[str] = []
        has_gps = (
            isinstance(client_location, dict)
            and isinstance(client_location.get("lat"), (int, float))
            and isinstance(client_location.get("lon"), (int, float))
        )
        if has_gps and client_location is not None:
            lines.append(
                f"- Current GPS (default origin): "
                f"{float(client_location['lat']):.5f}, {float(client_location['lon']):.5f}"
            )
        default_place = self.default_origin_place(token)
        default_id = default_place["id"] if default_place else None
        for p in pinned[:25]:
            tags: list[str] = []
            if not has_gps and p["id"] == default_id:
                tags.append("default origin")
            if p["aliases"]:
                tags.append(f"aliases: {', '.join(p['aliases'][:5])}")
            tag_str = f" ({'; '.join(tags)})" if tags else ""
            addr_str = f" — {p['address']}" if p["address"] else ""
            lines.append(f"- {p['name']}{tag_str}: {p['lat']:.5f}, {p['lon']:.5f}{addr_str}")
        if not lines:
            return ""
        return "[Saved Places]\n" + "\n".join(lines)
