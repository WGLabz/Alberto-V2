# Memory Agent — Runtime Architecture, Tool Contracts & Canonical Examples

**Authoritative Scope:** Internal 13-module architecture of `memory-agent`, independent reasoning & embedding model configuration, Master-exposed vs strictly internal tool boundaries, Console governance endpoints, and the 12 canonical data & API payload specifications.
**Related Documents:** [README.md](./README.md), [data-model.md](./data-model.md), [retrieval-and-ranking.md](./retrieval-and-ranking.md), [../bot-worker-design.md](../bot-worker-design.md)

---

## 1. Internal Logical Module Architecture (Single Worker Process)

All 13 logical components run **in-process** inside the `memory-agent` `bot-worker` (`services/bot-worker` configured with `MemoryAgentPlugin` — zero microservice sprawl):

| Module | Kind | Responsibility |
|---|---|---|
| **1. `MemoryAPI`** | FastAPI + A2A Executor | Verifies `mesh-hub` HMAC signature, constructs `CallerScopeToken`, enforces rate/payload caps, exposes A2A skills & Hub-proxied Console endpoints |
| **2. `MemoryOrchestrator`** | LangGraph `StateGraph` | Coordinates multi-step extraction, disambiguation, conflict analysis, and optional Deep Agents research synthesis (`StateBackend` only) |
| **3. `CaptureEngine`** | Deterministic + Graph Node | Runs synchronous `SecretScrubber`, validates source metadata, deduplicates `idempotency_key`, enqueues `capture_event` jobs |
| **4. `KnowledgeExtractionEngine`** | LLM Structured Output | Extracts `MemoryCandidate` entities/facts/temporal hints via `.with_structured_output(ExtractionBatch, method="json_schema")` and runs 3-tier Entity Resolution |
| **5. `TemporalEngine`** | Deterministic Domain Logic | Applies half-open `[valid_from, valid_to)` rules, source-tier dominance, `[:SUPERSEDES]` transitions, `'retracted'` error handling, and `[:CONFLICTS_WITH]` linking |
| **6. `ReconciliationEngine`** | Watcher + Diff Engine | Runs `watchfiles` over `/data/memory/markdown/`, diffs YAML frontmatter & section claims against LadybugDB, preserves user prose on conflict |
| **7. `RetrievalEngine`** | Deterministic Hybrid Query | Executes parallel Graph + Chroma + Markdown lookup, RRF + multiplier ranking across 6 intent profiles, and token-budgeted context packing |
| **8. `GraphRepository`** | Storage Adapter | Encapsulates single `ladybug.Database` instance, parameterized Cypher queries (zero string interpolation!), `type_registry` enforcement, and `RELATED` edge maintenance |
| **9. `VectorRepository`** | Storage Adapter | Encapsulates `chromadb.PersistentClient(anonymized_telemetry=False)`, mandatory `scope_key` `where` pre-filtering, and collection generation switching |
| **10. `MarkdownManager`** | Storage Adapter | Path-jail validation, tolerant YAML frontmatter parser, atomic temp+`fsync`+`os.replace` writer, optimistic `if_match_hash` checks |
| **11. `RetentionManager`** | Governance Module | Executes tombstone-first cascading deletes (`tombstones.jsonl` + SQLite + Chroma + Markdown + LadybugDB) and scheduled TTL sweeps |
| **12. `IndexManager`** | Maintenance Module | Blue/green Chroma rebuilds, embedding model migrations, startup drift verification, and quiesced `BackupManager` snapshots |
| **13. `DurableJobProcessor`** | Async Single-Writer Loop | Pulls `memory_jobs` in causal `ordering_key` order, executes pre-assigned ULID saga steps, retries with backoff, quarantines poison jobs |

---

## 2. Independent Model Configuration

`memory-agent` maintains **two decoupled model configurations**, both using Butler v2's canonical `llm_endpoints` system (never introducing a competing model client):

1. **Reasoning Model (Bound via `agent_runtime_configs` -> `init_chat_model`):**
   - **Default in Butler v2:** `llm_endpoint_id = "omlx-mini"` (remote 16 GB Mac mini running **oMLX** `openai_compatible`, e.g., `Qwen3-8B-4bit` or `Qwen3-14B-4bit`).
   - **Parameters:** `temperature = 0.0` (deterministic structured extraction & entity disambiguation), `max_tokens = 2048`, `extra_body = {"enable_thinking": false}` on routine extraction jobs (`enable_thinking: true` opted in only on deep conflict/synthesis tasks), `stream_usage = True`.
   - **Cloud Upgrade / Fallback:** Can independently switch to Claude/GPT/Gemini via `llm_endpoints` + `.with_fallbacks([...])` without touching `master` or other specialists.
   - **Outage Handling:** If the reasoning model is unreachable (`ConnectTimeout` / `503`), read-only structured/vector queries (`get_memory_context`, `search_memory`, `query_graph`, `read_knowledge`) **continue working at 100% availability** (only `EmbeddingProvider` is needed for vector similarity, with Graph + keyword fallback if oMLX is completely asleep!), while queued `capture_event` / `reconcile_markdown` jobs wait cleanly in `memory_queue.db` without data loss.
2. **Embedding Model (Bound via `EmbeddingProvider`):**
   - Configured independently (`embedding_endpoint_id` + `embedding_model_name` + `dimensions`), defaulting to `omlx-mini` `POST /v1/embeddings` (`BAAI/bge-m3`, `1024`-d) with local CPU `FastEmbed` or cloud adapter options. Changing this triggers a blue/green Chroma rebuild in `IndexManager` without changing the reasoning LLM.

---

## 3. Capability Boundaries: Master-Exposed vs Strictly Internal Operations

> **Hard Security Rule:** Raw Cypher execution, raw SQL queries, arbitrary filesystem paths, and direct Chroma collection access are **never** exposed as LLM tools to Master, specialists, or `memory-agent`'s own internal LLM nodes.

| Logical Operation | Exposed to `Master` (via `mesh-hub` A2A)? | Exposed to Console Owner UI (via `mesh-hub` REST)? | Strictly Internal to `memory-agent`? | Notes |
|---|---|---|---|---|
| **`get_memory_context`** | **Yes (Primary Read)** | Yes | — | Returns ranked, token-bounded active facts + rationale + history + conflict flags |
| **`search_memory`** | **Yes** | Yes | — | Hybrid / filtered search returning structured memory cards with provenance |
| **`read_knowledge`** | **Yes** | Yes | — | Reads authorized Markdown document or section by `doc_id` / logical slug |
| **`capture_memory`** | **Yes (Async Outbox)** | Yes | — | Submits selective observation from any of the 5 sources for extraction & storage |
| **`update_memory`** | **Yes (Explicit User Edit/Correction)** | Yes | — | Applies Tier 1 user correction or resolves a `disputed` conflict synchronously |
| **`delete_memory`** | **Yes (User Command Only)** | Yes | — | Requires `trust=user_command`; executes tombstone-backed cascading delete |
| **`query_graph`** *(Parameterized)* | **Limited** (`entity_neighborhood` / `fact_lineage` templates only — **no raw Cypher!**) | Yes (Graph Explorer API) | Raw Cypher stays internal | Prevents Cypher injection while supporting structured relationship inspection |
| **`search_semantic`** | **No** (subsumed by `search_memory` / `get_memory_context`) | Diagnostic UI only | **Internal (`RetrievalEngine`)** | Keeps Master interface small and avoids bypassing Graph/conflict context |
| **`extract_entities`** | **No** | No | **Internal (`KnowledgeExtractionEngine`)** | Invoked inside durable capture & reconciliation sagas |
| **`reconcile_memory`** | **No** | Manual `"Sync Now"` button | **Internal (`ReconciliationEngine`)** | Triggered automatically by `watchfiles` or Console button |
| **`manage_indexes`** | **No** | Admin Console only (`rebuild` / `status` / `backup`) | **Internal (`IndexManager`)** | Never callable by LLM prompts |

---

## 4. Canonical Data & API Examples (§5.5 Reference Payloads)

> **Distinction Note:** Examples `4.1`–`4.7` show **conceptual storage records** matching the schemas in [graph-schema.md](./graph-schema.md), [markdown-architecture.md](./markdown-architecture.md), and [vector-and-embeddings.md](./vector-and-embeddings.md); Examples `4.8`–`4.12` specify **wire-level JSON request/response contracts** enforced via Pydantic v2 models at implementation time.

### 4.1 Unified Logical Memory Record (Returned to Console / Inspector)
```json
{
  "memory_id": "fct_01JEF910V1W2X3Y4Z5A6B7C8D9",
  "record_type": "temporal_fact",
  "statement": "Project Q1 Launch target date is 2027-02-15.",
  "scope": "project",
  "owner_id": "q1-launch",
  "sensitivity": "standard",
  "status": "active",
  "temporal": {
    "valid_from": "2026-12-06T10:00:00Z",
    "valid_to": null,
    "recorded_at": "2026-12-06T10:00:12Z",
    "superseded_at": null,
    "supersedes_ids": ["fct_01JED001OLDLAUNCH000000001"]
  },
  "provenance": {
    "source_tier": 2,
    "source_type": "markdown_doc",
    "confidence": 0.96,
    "source_ref": "doc_01JEF909Q1PLAN000000000001",
    "markdown_path": "projects/q1-launch/decisions/DEC-20261206-schedule.md"
  },
  "sync_status": "synced"
}
```

### 4.2 Entity Record (`LadybugDB Entity`)
```json
{
  "id": "ent_01JEF8K2M4R9Q3V7W8X9Y0Z1A2",
  "entity_type": "Person",
  "canonical_name": "Sarah Chen",
  "normalized_key": "person:sarah_chen",
  "aliases": ["Sarah", "sarah.chen@acme.io"],
  "summary": "VP of Product at Acme Corp; primary stakeholder on Q1 Launch.",
  "properties_json": "{\"email\": \"sarah.chen@acme.io\", \"role\": \"VP Product\", \"timezone\": \"America/Los_Angeles\"}",
  "scope": "project",
  "owner_id": "q1-launch",
  "sensitivity": "personal",
  "status": "active",
  "merged_into_id": "",
  "type_version": 1,
  "created_at": "2026-11-15T09:00:00Z",
  "updated_at": "2026-12-06T10:00:12Z"
}
```

### 4.3 Materialized Relationship Record (`LadybugDB RELATED` Edge)
```json
{
  "from_entity_id": "ent_01JEF8K2M4R9Q3V7W8X9Y0Z1A2",
  "to_entity_id": "ent_01JEF8PROJ0Q1LAUNCH0000001",
  "predicate": "WORKS_ON",
  "scope": "project",
  "owner_id": "q1-launch",
  "active_fact_count": 1,
  "latest_fact_id": "fct_01JEF8W0RK0NSARAH000000001",
  "updated_at": "2026-11-15T09:00:05Z"
}
```

### 4.4 Bi-Temporal Fact Record + Supersession Link (`LadybugDB Fact`)
```json
{
  "id": "fct_01JEF910V1W2X3Y4Z5A6B7C8D9",
  "predicate": "HAS_MILESTONE_DATE",
  "subject_id": "ent_01JEF8PROJ0Q1LAUNCH0000001",
  "object_id": "",
  "value_json": "{\"milestone\": \"public_launch\", \"date\": \"2027-02-15\"}",
  "statement": "Q1 Launch public release date is scheduled for 2027-02-15.",
  "fact_fingerprint": "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
  "valid_from": "2026-12-06T10:00:00Z",
  "valid_to": null,
  "recorded_at": "2026-12-06T10:00:12Z",
  "superseded_at": null,
  "status": "active",
  "confidence": 0.96,
  "source_tier": 2,
  "source_type": "markdown_doc",
  "source_ref": "doc_01JEF909Q1PLAN000000000001",
  "cardinality_mode": "single_active",
  "scope": "project",
  "owner_id": "q1-launch",
  "sensitivity": "standard",
  "supersedes_edge": {
    "target_fact_id": "fct_01JED001OLDLAUNCH000000001",
    "reason": "decision_evolved",
    "prior_statement": "Q1 Launch public release date is scheduled for 2027-02-01."
  }
}
```

### 4.5 Provenance Metadata (`Episode` Node + Source Envelope)
```json
{
  "episode": {
    "id": "ep_01JEF8KG1T2Y4U6I8O0P2A4S6D",
    "source_kind": "specialist_outcome",
    "origin_agent_id": "agent_gmail_work",
    "request_id": "req_77420c1a",
    "external_ref": "gmail://thread/1939c82a10f",
    "scope": "project",
    "owner_id": "q1-launch",
    "captured_at": "2026-12-06T09:45:00Z",
    "summary": "Confirmed with Sarah Chen via Work Gmail thread that security review signed off."
  }
}
```

### 4.6 Markdown Document (`/data/memory/markdown/projects/q1-launch/decisions/DEC-20261206-schedule.md`)
```markdown
---
id: doc_01JEF909Q1PLAN000000000001
title: "Q1 Launch Date Moved to Feb 15, 2027"
doc_type: decision
scope: project
owner_id: q1-launch
sensitivity: standard
status: active
version: 2
valid_from: "2026-12-06T10:00:00Z"
valid_to: null
provenance:
  origin: user_edited
  created_at: "2026-12-06T10:00:00Z"
  updated_at: "2026-12-06T10:00:10Z"
  last_editor: "user:usr_primary"
entity_refs:
  - ent_01JEF8PROJ0Q1LAUNCH0000001
  - ent_01JEF8K2M4R9Q3V7W8X9Y0Z1A2
fact_refs:
  - fct_01JEF910V1W2X3Y4Z5A6B7C8D9
tags: [release, schedule, q1]
---

## Decision
Move Q1 public launch from **2027-02-01** to **2027-02-15** so Sarah Chen's team has two weeks for beta migration testing.
```

### 4.7 Chroma Vector Metadata Record
```json
{
  "id": "vec_fct_01JEF910V1W2X3Y4Z5A6B7C8D9",
  "document": "[Q1 Launch (Project)] Q1 Launch public release date is scheduled for 2027-02-15.",
  "metadata": {
    "record_kind": "fact",
    "source_id": "fct_01JEF910V1W2X3Y4Z5A6B7C8D9",
    "chunk_index": 0,
    "section_heading": "",
    "scope": "project",
    "owner_id": "q1-launch",
    "scope_key": "project:q1-launch",
    "sensitivity": "standard",
    "status": "active",
    "is_archived": false,
    "source_tier": 2,
    "confidence": 0.96,
    "valid_from_epoch": 1796551200,
    "valid_to_epoch": 253402300799,
    "recorded_at_epoch": 1796551212,
    "content_sha256": "9f86d081884c7d659a2feaa0c55ad015"
  }
}
```

### 4.8 Memory Retrieval Request (`get_memory_context` Wire Schema)
```json
{
  "query": "What is the current Q1 launch date for Sarah's project and why did it change?",
  "query_intent": "historical_timeline",
  "requested_scopes": [
    {"scope": "global", "owner_id": "system"},
    {"scope": "user", "owner_id": "usr_primary"},
    {"scope": "project", "owner_id": "q1-launch"}
  ],
  "destination_trust_zone": "untrusted_input",
  "as_of_valid_time": null,
  "include_historical": true,
  "max_tokens": 1800
}
```

### 4.9 Memory Retrieval Response (`MemoryContextResponse` Wire Schema)
```json
{
  "request_id": "req_9910ab",
  "resolved_intent": "historical_timeline",
  "applied_scopes": ["global:system", "user:usr_primary", "project:q1-launch"],
  "token_estimate": 310,
  "active_facts": [
    {
      "fact_id": "fct_01JEF910V1W2X3Y4Z5A6B7C8D9",
      "statement": "Q1 Launch public release date is scheduled for 2027-02-15.",
      "valid_from": "2026-12-06T10:00:00Z",
      "source_tier": 2,
      "confidence": 0.96,
      "source_ref": "doc_01JEF909Q1PLAN000000000001",
      "score_breakdown": {
        "matched_channels": ["graph", "vector", "markdown"],
        "rrf_score": 0.0548,
        "trust_multiplier": 1.125,
        "conf_multiplier": 0.988,
        "temp_multiplier": 1.0,
        "final_score": 0.0609
      }
    }
  ],
  "narrative_excerpts": [
    {
      "doc_id": "doc_01JEF909Q1PLAN000000000001",
      "rel_path": "projects/q1-launch/decisions/DEC-20261206-schedule.md",
      "section": "Decision",
      "excerpt": "Move Q1 public launch from 2027-02-01 to 2027-02-15 so Sarah Chen's team has two weeks for beta migration testing."
    }
  ],
  "historical_lineage": [
    {
      "fact_id": "fct_01JED001OLDLAUNCH000000001",
      "status": "superseded",
      "statement": "Q1 Launch public release date is scheduled for 2027-02-01.",
      "valid_from": "2026-11-01T00:00:00Z",
      "valid_to": "2026-12-06T10:00:00Z",
      "superseded_by": "fct_01JEF910V1W2X3Y4Z5A6B7C8D9",
      "reason": "decision_evolved"
    }
  ],
  "conflicts": []
}
```

### 4.10 Capture Request (`capture_memory` Wire Schema)
```json
{
  "idempotency_key": "capture:req_77420c1a:gmail_outcome",
  "source_kind": "specialist_outcome",
  "origin_agent_id": "agent_gmail_work",
  "target_scope": {"scope": "project", "owner_id": "q1-launch"},
  "sensitivity_hint": "standard",
  "external_ref": "gmail://thread/1939c82a10f",
  "observed_at": "2026-12-06T09:45:00Z",
  "content": "Drafted confirmation email to Sarah Chen (sarah.chen@acme.io) noting security review passed for Q1 Launch."
}
```

### 4.11 Durable Reconciliation Job Record (`memory_queue.db` `memory_jobs`)
```json
{
  "job_id": "job_01JEF909REC0N0000000000001",
  "job_type": "reconcile_markdown",
  "idempotency_key": "md:doc_01JEF909Q1PLAN000000000001:4c8e91f2a0",
  "ordering_key": "doc:doc_01JEF909Q1PLAN000000000001",
  "priority": 50,
  "status": "completed",
  "payload_json": {
    "doc_id": "doc_01JEF909Q1PLAN000000000001",
    "rel_path": "projects/q1-launch/decisions/DEC-20261206-schedule.md",
    "content_hash": "4c8e91f2a0..."
  },
  "extract_step": "done",
  "markdown_step": "done",
  "graph_step": "done",
  "vector_step": "done",
  "attempt_count": 1
}
```

### 4.12 Irreversible Deletion Request & Receipt (`delete_memory` Wire Schema)
```json
{
  "request": {
    "target_kind": "fact",
    "target_id": "fct_01JEF999BADFACT00000000001",
    "cascade_markdown_refs": true,
    "reason": "user_requested_forget"
  },
  "response": {
    "tombstone_id": "tmb_01JEF999TMB000000000000001",
    "target_id": "fct_01JEF999BADFACT00000000001",
    "purged": {
      "graph_nodes_deleted": 1,
      "vector_ids_deleted": 1,
      "markdown_refs_removed": 1,
      "tombstone_persisted": true
    },
    "deleted_at": "2026-12-06T16:20:00Z"
  }
}
```
