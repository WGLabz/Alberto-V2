# Memory Agent — Canonical Data Model

**Authoritative Scope:** Boundary rules between Graph, Markdown, and Vector stores; evaluation of fact representation models; canonical `Entity`, `Fact`, `Document`, and `Episode` schemas; stable identifiers; duplicate detection and entity resolution.
**Related Documents:** [README.md](./README.md), [temporal-model.md](./temporal-model.md), [graph-schema.md](./graph-schema.md), [markdown-architecture.md](./markdown-architecture.md)

---

## 1. Boundary Rules: What Belongs in Graph vs Markdown vs Vector

Graph DB and Markdown are **complementary authoritative stores**, never redundant mirrors of identical payloads:

| Knowledge Kind | Authoritative Store | Cross-Store Representation | Concrete Examples |
|---|---|---|---|
| **Atomic Entities & Identity Aliases** | **Graph DB (`Entity`)** | Referenced in Markdown frontmatter (`entity_refs`); summary embedded in Chroma | Person `Sarah Chen`, Project `Butler v2`, Server `Mac mini oMLX`, Org `Acme Corp` |
| **Typed Relationships & Discrete Temporal Facts** | **Graph DB (`Fact` + `RELATED`)** | Cited in Markdown if extracted from a note (`DOCUMENTED_IN`); statement embedded in Chroma | *"Butler v2 uses LadybugDB (valid 2026-12-06..)"*, *"User is allergic to peanuts"*, *"Q1 launch moved from Feb 1 to Feb 15"* |
| **Architectural / Personal Decisions & Rationale** | **Markdown (`decisions/*.md`)** for full narrative context & trade-offs + **Graph DB (`Entity:Decision` + `Fact`)** for structured status/supersession links | Chunked & embedded in Chroma with `doc_id` pointer | `DEC-20261206-omlx.md` explaining *why* Mac mini oMLX was chosen, linked to `Fact(Butler v2, USES_RUNTIME, oMLX)` |
| **Long-Form Project Notes, Meeting Summaries & Reference Guides** | **Markdown (`projects/`, `knowledge/`, `users/`)** | `Document` stub node in Graph + extracted high-confidence entities/facts; section chunks in Chroma | Multi-paragraph homelab network guide, research synthesis on tax rules, personal reading notes |
| **Similarity Vectors & Semantic Chunks** | **None (Chroma is Derived Only)** | Keyed by `source_kind` + `source_id` (`fct_*`, `ent_*`, `doc_*#chunk_N`) | 768-d / 1024-d float vectors + scalar filter metadata |

> **Anti-Duplication Invariant:** Never paste multi-kilobyte narrative prose into LadybugDB node properties (`summary` is capped at `<= 500` chars), and never treat Markdown prose regexes as the query engine for multi-hop temporal facts.

---

## 2. Architectural Investigation: Representing Facts in the Graph

Section 3.1 requires evaluating how structured facts should be represented when multiple facts about the same entity or relationship exist across time, confidence levels, and sources.

### Options Evaluated

| Criterion | Option A: Direct Edges with Properties Only `(E1)-[:REL {valid_from...}]->(E2)` | Option B: Pure Explicit `Fact` Nodes Only `(E1)<-[:SUBJ]-(Fact)-[:OBJ]->(E2)` | Option C (Selected): Hybrid — Explicit `Fact` Nodes + Materialized `RELATED` Edges |
|---|---|---|---|
| **Multiple temporal facts on same pair** |Awkward in Cypher; parallel edges between identical nodes complicate updates and uniqueness | First-class (`fct_1` for 2025, `fct_2` for 2026) | **First-class** (`Fact` nodes hold full bi-temporal history) |
| **Unary / attribute facts over time** (e.g., status, preference, role title) | Forces either overwriting node properties (destroying history!) or creating synthetic literal nodes | Native (`Fact` has `subject_id` + `value_json`, `object_id = NULL`) | **Native** (`Fact` handles both relational and attribute claims uniformly) |
| **Supersession & contradiction links** (`Fact B supersedes Fact A`) | **Impossible in property graphs** (edges cannot connect to edges in Cypher) | Native `(FactB)-[:SUPERSEDES]->(FactA)` and `[:CONFLICTS_WITH]` | **Native** edge-to-edge provenance and conflict chains |
| **LadybugDB static DDL compatibility** | Requires a separate `CREATE REL TABLE` per `(SrcType, RelType, DstType)` triple — combinatorial schema explosion | Fixed physical tables | **Fixed physical tables** (zero runtime DDL churn) |
| **Neighborhood traversal speed** (`k`-hop related entities) | Fast (`1` hop per relationship) | Slower (`2` hops per relationship through `Fact` intermediate) | **Fast** (`1` hop via materialized `(Entity)-[:RELATED]->(Entity)` edge, drill into `Fact` nodes for temporal/provenance detail) |

### Decision: Option C — Hybrid Explicit `Fact` Nodes + Materialized `RELATED` Summary Edges
- Every structured assertion (whether linking two entities or stating a time-bounded attribute/preference of one entity) is persisted as a first-class **`Fact` node**.
- Whenever one or more `status = 'active'` relational `Fact` nodes exist between `Entity A` and `Entity B` for predicate `P`, `GraphRepository` transactionally upserts a single lightweight `(A)-[:RELATED {predicate: P, scope, active_fact_count, latest_fact_id}]->(B)` edge (and removes it when `active_fact_count` drops to `0`).
- Result: fast 1–2 hop graph neighborhood discovery **and** complete bi-temporal, multi-source, auditable fact history without edge-to-edge limitations.

---

## 3. Identifier & Naming Scheme

All authoritative records use **prefixed, lowercase Crockford Base32 ULIDs** (`<prefix>_<26-char-ulid>`):

| Record Type | Prefix | Example | Properties |
|---|---|---|---|
| **Entity** | `ent_` | `ent_01JEF8K2M4R9Q3V7W8X9Y0Z1A2` | Lexicographically k-sortable by creation ms, immutable across renames/merges |
| **Fact** | `fct_` | `fct_01JEF8K9P2M1N4B6V8C0X2Z4A6` | Immutable per discrete assertion; superseding creates a new `fct_*` |
| **Markdown Document** | `doc_` | `doc_01JEF8KD7H3J5K7L9M1N3P5Q7R` | Stored in YAML frontmatter (`id:`); survives file renames/moves across folders |
| **Episode / Source Event** | `ep_` | `ep_01JEF8KG1T2Y4U6I8O0P2A4S6D` | Anchors provenance to originating chat turn, specialist task, integration fetch, or file upload |
| **Durable Job** | `job_` | `job_01JEF8KM5W7E9R1T3Y5U7I9O1P` | Tracks outbox execution in `memory_queue.db` |
| **Deletion Tombstone** | `tmb_` | `tmb_01JEF8KR8Z0X2C4V6B8N0M2Q4W` | Permanent anti-resurrection marker |

---

## 4. Logical Record Definitions

### 4.1 `Entity`
Represents a canonical real-world or conceptual thing (`Person`, `Project`, `Organization`, `Decision`, `System`, `Location`, `Topic`, `PreferenceDomain`, or dynamically registered type).

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | `str` (`ent_*`) | Yes | Immutable primary key |
| `entity_type` | `str` | Yes | Validated against `type_registry` (`PascalCase`, e.g., `Person`, `Project`, `System`) |
| `canonical_name` | `str` | Yes | Human display name (`"Sarah Chen"`, `"Butler v2"`) |
| `normalized_key` | `str` | Yes | Lowercased, punctuation-normalized lookup key (`"person:sarah_chen"`) scoped per `(scope, owner_id)` |
| `aliases` | `list[str]` | Yes | Known alternate names, handles, or emails (`["Sarah", "sarah.chen@acme.com"]`) |
| `summary` | `str` (`<=500` chars) | Yes | Concise current description synthesized from active facts |
| `properties_json` | `dict` (JSON) | Yes | Type-validated intrinsic non-temporal metadata (e.g., `{"timezone": "Asia/Kolkata"}`) |
| `scope` | `ScopeEnum` | Yes | `global` \| `user` \| `project` \| `agent_private` |
| `owner_id` | `str` | Yes | `"system"`, `<user_id>`, `<project_slug>`, or `<agent_id>` |
| `sensitivity` | `SensitivityEnum` | Yes | `standard` \| `personal` \| `restricted` |
| `status` | `EntityStatusEnum` | Yes | `active` \| `merged` \| `archived` \| `deleted_tombstone` |
| `merged_into_id` | `str \| None` | No | Target `ent_*` if deduplicated/merged (preserves inbound reference resolution) |
| `type_version` | `int` | Yes | Schema version of `entity_type` in `type_registry` at last validation |
| `created_at` / `updated_at` | `datetime` (UTC) | Yes | Creation and last metadata update timestamps |

### 4.2 `Fact`
Represents a single structured, scoped, provenance-backed claim with full bi-temporal validity.

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | `str` (`fct_*`) | Yes | Immutable primary key |
| `predicate` | `str` | Yes | Validated relationship or attribute type (`UPPER_SNAKE_CASE`, e.g., `WORKS_ON`, `HAS_LAUNCH_DATE`, `PREFERS_DIET`) |
| `subject_id` | `str` (`ent_*`) | Yes | Subject entity ID |
| `object_id` | `str \| None` (`ent_*`) | No | Target entity ID for entity-to-entity facts; `None` for attribute/value facts |
| `value_json` | `str \| None` | No | Typed JSON scalar/object for attribute facts (e.g., `{"date": "2027-02-15"}` or `"vegetarian"`) |
| `statement` | `str` | Yes | Canonical natural-language rendering (*"Project Q1 Launch has target date 2027-02-15"*) used for search & context injection |
| `fact_fingerprint` | `str` | Yes | SHA-256 of `(scope, owner_id, subject_id, predicate, object_id \| canonical_value)` for exact duplicate detection |
| `valid_from` | `datetime \| None` | No | UTC timestamp when true in real world (`None` = unknown start / timeless) |
| `valid_to` | `datetime \| None` | No | UTC timestamp when ceased being true (`None` = ongoing / currently valid) |
| `recorded_at` | `datetime` | Yes | UTC transaction time when Butler persisted this fact |
| `superseded_at` | `datetime \| None` | No | UTC transaction time when superseded or retracted |
| `status` | `FactStatusEnum` | Yes | `active` \| `historical` \| `superseded` \| `retracted` \| `disputed` \| `deleted_tombstone` |
| `confidence` | `float` (`0.0..1.0`) | Yes | Calibrated confidence bounded by `source_tier` ceiling |
| `source_tier` | `int` (`1..7`) | Yes | Reliability rank (`1` = explicit user correction .. `7` = LLM inference) |
| `source_type` | `str` | Yes | `user_correction`, `markdown_doc`, `integration_api`, `user_chat`, `specialist_summary`, `uploaded_file`, `llm_inference` |
| `source_ref` | `str` | Yes | Pointer to `ep_*`, `doc_*`, or external URI/message ID |
| `scope` / `owner_id` / `sensitivity` | `str` | Yes | Mandatory access-control metadata |

### 4.3 `Document` (Graph Stub for Markdown Narrative)
Mirrors each `.md` file inside `/data/memory/markdown/` so Cypher queries can traverse from entities/facts straight to authoritative Markdown narratives.

- Fields: `id` (`doc_*`), `rel_path`, `doc_type` (`note` | `decision` | `profile` | `project_overview` | `agent_note` | `archive`), `title`, `scope`, `owner_id`, `sensitivity`, `content_hash` (SHA-256), `version` (`int`), `sync_status` (`synced` | `pending` | `conflict` | `parse_error`), `updated_at`.

### 4.4 `Episode` (Source Provenance Node)
Lightweight provenance anchor representing the bounded event from which candidates were extracted (never stores raw inbox dumps or secrets).

- Fields: `id` (`ep_*`), `source_kind` (`user_chat` | `master_decision` | `specialist_outcome` | `integration_data` | `uploaded_file` | `markdown_edit`), `origin_agent_id`, `request_id`, `external_ref`, `scope`, `owner_id`, `captured_at`, `summary` (`<= 300` chars).

---

## 5. Duplicate Detection & Entity Resolution Pipeline

Uncontrolled LLM entity extraction quickly fragments `"Sarah"`, `"Sarah Chen"`, and `"sarah.chen@acme.com"` into three disconnected nodes. `memory-agent` runs a **3-tier deterministic-first entity resolution pipeline** inside the same `(scope, owner_id)` visibility boundary (never merging across isolated `agent_private` scopes):

1. **Tier 1 — Exact Canonical / Identifier Match (`0` LLM tokens, Auto-Merge):**
   - Exact match on `normalized_key` (`type + slug`) OR exact unique identifier match inside `aliases` / `properties_json` (email address, GitHub handle, domain URL, explicit `ent_*` ID from Markdown frontmatter).
2. **Tier 2 — Scoped Candidate Blocking + Structural Similarity (`0` LLM tokens):**
   - Query existing `Entity` nodes of compatible `entity_type` within authorized scope matching Jaro-Winkler / trigram prefix (`>= 0.85`) on `canonical_name` or `aliases`, plus Chroma top-5 `Entity` summary similarity (`>= 0.88`).
   - If zero candidates match: create new `Entity` (`ent_*`).
3. **Tier 3 — Constrained LLM Disambiguation (Ambiguous Candidates `0.75..0.94`):**
   - Provide candidate `Entity` summaries + 1-hop active `RELATED` neighborhood to `memory-agent`'s reasoning model using grammar-constrained `.with_structured_output(EntityResolutionDecision, method="json_schema")`:
     - `match_existing(ent_id, add_alias)` if confidence `>= 0.85` -> attaches new alias and binds `Fact` to existing `ent_id`.
     - `create_distinct()` if clearly different people/projects sharing a first name (e.g., *"Sarah Chen (Acme)"* vs *"Sarah Jenkins (Dentist)"*).
     - `keep_separate_with_possible_duplicate_edge()` if uncertain -> creates separate entity rather than corrupting two real entities together!
4. **Reversible User/Admin Entity Merge:**
   - If two entities are merged later, the secondary entity is marked `status = 'merged'`, `merged_into_id = primary_id` (preserving old `ent_*` references in existing Markdown frontmatter!), all inbound/outbound `Fact` edges are repointed transactionally to `primary_id`, and `operation_journal` records the exact repointed `fct_*` list so accidental merges can be undone cleanly.
