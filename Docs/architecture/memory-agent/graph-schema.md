# Memory Agent — Graph Schema & Flexible Type Registry

**Authoritative Scope:** Physical LadybugDB Cypher DDL, mapping dynamic semantic types onto static columnar tables, baseline entity & predicate catalogs, SQLite-backed Flexible Type Registry, LLM-proposed type governance, and schema migration strategy.
**Related Documents:** [data-model.md](./data-model.md), [temporal-model.md](./temporal-model.md), [technology-decisions.md](./technology-decisions.md), [adrs.md](./adrs.md)

---

## 1. Resolving the Columnar DDL vs Dynamic Schema Tension

**Verified LadybugDB Constraint:** LadybugDB (embedded columnar property graph) requires statically typed `NODE TABLE` and `REL TABLE (FROM TableA TO TableB)` definitions. Allowing an agent or runtime to execute `CREATE NODE TABLE` / `CREATE REL TABLE` dynamically for every new semantic entity or relationship type creates:
1. $O(N^2 \times M)$ relationship-table proliferation because Cypher edge tables bind explicit endpoint node tables.
2. Exclusive DDL write stalls and fragile backup/restore compatibility across instances.
3. Injection / schema-pollution risks if an LLM proposes malformed type names.

**Architectural Solution (Envelope Physical Graph + Registry-Validated Logical Types):**
- **Physical Layer (LadybugDB):** Fixed, strongly typed **4 Node Tables** (`Entity`, `Fact`, `Document`, `Episode`) and **7 Relationship Tables** (`ABOUT_SUBJECT`, `ABOUT_OBJECT`, `RELATED`, `SUPERSEDES`, `CONFLICTS_WITH`, `DOCUMENTED_IN`, `EXTRACTED_FROM`). Zero runtime DDL changes are ever required to add new semantic types.
- **Logical Type Layer (`type_registry` in `memory_meta.db` + Pydantic v2):** Every `Entity.entity_type` and `Fact.predicate` is strictly validated against the Type Registry before `GraphRepository` permits any write.

---

## 2. Physical LadybugDB Schema (Cypher DDL)

```cypher
-- ============================================================================
-- 1. NODE TABLES (4 Canonical Envelope Tables)
-- ============================================================================

CREATE NODE TABLE Entity (
    id              STRING,
    entity_type     STRING,      -- e.g. 'Person', 'Project', 'Decision', 'System'
    canonical_name  STRING,
    normalized_key  STRING,      -- '<entity_type_lower>:<slug>'
    aliases         STRING[],
    summary         STRING,
    properties_json STRING,      -- Registry-validated JSON object
    scope           STRING,      -- 'global' | 'user' | 'project' | 'agent_private'
    owner_id        STRING,
    sensitivity     STRING,      -- 'standard' | 'personal' | 'restricted'
    status          STRING,      -- 'active' | 'merged' | 'archived' | 'deleted_tombstone'
    merged_into_id  STRING,      -- '' when active; target 'ent_*' when merged
    type_version    INT64,
    created_at      TIMESTAMP,
    updated_at      TIMESTAMP,
    PRIMARY KEY (id)
);

CREATE NODE TABLE Fact (
    id               STRING,
    predicate        STRING,     -- e.g. 'WORKS_ON', 'DECIDED', 'USES_TECHNOLOGY', 'PREFERS'
    subject_id       STRING,
    object_id        STRING,     -- '' for unary/attribute facts; 'ent_*' for relational facts
    value_json       STRING,     -- JSON value for attribute facts; '' if purely relational
    statement        STRING,     -- Canonical human-readable sentence
    fact_fingerprint STRING,     -- SHA-256 deduplication key
    valid_from       TIMESTAMP,  -- NULL if unknown/timeless
    valid_to         TIMESTAMP,  -- NULL if currently valid / open-ended
    recorded_at      TIMESTAMP,
    superseded_at    TIMESTAMP,  -- NULL unless superseded or retracted
    status           STRING,     -- 'active' | 'historical' | 'superseded' | 'retracted' | 'disputed' | 'deleted_tombstone'
    confidence       DOUBLE,
    source_tier      INT64,      -- 1 (highest: user correction) .. 7 (lowest: LLM inference)
    source_type      STRING,
    source_ref       STRING,
    cardinality_mode STRING,     -- 'single_active' | 'multi_active' (from type_registry)
    scope            STRING,
    owner_id         STRING,
    sensitivity      STRING,
    type_version     INT64,
    PRIMARY KEY (id)
);

CREATE NODE TABLE Document (
    id              STRING,      -- 'doc_*' matching Markdown YAML frontmatter
    rel_path        STRING,      -- relative to /data/memory/markdown/
    doc_type        STRING,      -- 'decision' | 'project_overview' | 'note' | 'profile' | 'agent_note' | 'archive'
    title           STRING,
    scope           STRING,
    owner_id        STRING,
    sensitivity     STRING,
    content_hash    STRING,      -- SHA-256 of raw file
    version         INT64,
    sync_status     STRING,      -- 'synced' | 'pending' | 'conflict' | 'parse_error'
    updated_at      TIMESTAMP,
    PRIMARY KEY (id)
);

CREATE NODE TABLE Episode (
    id              STRING,      -- 'ep_*'
    source_kind     STRING,      -- 'user_chat' | 'master_decision' | 'specialist_outcome' | 'integration_data' | 'uploaded_file' | 'markdown_edit'
    origin_agent_id STRING,
    request_id      STRING,
    external_ref    STRING,
    scope           STRING,
    owner_id        STRING,
    captured_at     TIMESTAMP,
    summary         STRING,
    PRIMARY KEY (id)
);

-- ============================================================================
-- 2. RELATIONSHIP TABLES (7 Typed Structural & Provenance Edges)
-- ============================================================================

CREATE REL TABLE ABOUT_SUBJECT (FROM Fact TO Entity, role STRING);
CREATE REL TABLE ABOUT_OBJECT  (FROM Fact TO Entity, role STRING);

-- Materialized active summary edge for fast 1-2 hop neighborhood traversal
CREATE REL TABLE RELATED (
    FROM Entity TO Entity,
    predicate         STRING,
    scope             STRING,
    owner_id          STRING,
    active_fact_count INT64,
    latest_fact_id    STRING,
    updated_at        TIMESTAMP
);

-- Temporal & Epistemic Fact-to-Fact Lineage
CREATE REL TABLE SUPERSEDES (
    FROM Fact TO Fact,
    reason     STRING,           -- 'state_change' | 'decision_evolved' | 'error_correction'
    created_at TIMESTAMP
);

CREATE REL TABLE CONFLICTS_WITH (
    FROM Fact TO Fact,
    conflict_type     STRING,    -- 'exclusive_value' | 'temporal_overlap' | 'source_disagreement'
    resolution_status STRING,    -- 'open' | 'resolved_keep_src' | 'resolved_keep_dst'
    detected_at       TIMESTAMP
);

-- Cross-Store & Provenance Links
CREATE REL TABLE DOCUMENTED_IN  (FROM Fact TO Document, section_anchor STRING);
CREATE REL TABLE EXTRACTED_FROM (FROM Fact TO Episode, extraction_method STRING);
```

---

## 3. Baseline Built-In Schema (`type_version = 1`)

Shipped immutable baseline types seeded into `type_registry` at boot:

### 3.1 Baseline Entity Types (10 Core Types)
| `entity_type` | Naming | Required `properties_json` Keys | Optional Keys | Typical Scope |
|---|---|---|---|---|
| `Person` | `PascalCase` | `[]` | `email`, `phone`, `role`, `relationship_to_user`, `timezone` | `user`, `project` |
| `Organization` | `PascalCase` | `[]` | `domain`, `industry`, `url` | `user`, `project`, `global` |
| `Project` | `PascalCase` | `slug` | `repo_path`, `lifecycle_stage`, `target_date` | `project`, `user` |
| `Decision` | `PascalCase` | `decision_code` | `decision_status`, `decided_by` | `project`, `user`, `global` |
| `System` | `PascalCase` | `[]` | `kind` (`service`\|`hardware`\|`database`\|`model`), `hostname`, `os` | `project`, `user`, `global` |
| `DocumentArtifact` | `PascalCase` | `[]` | `mime_type`, `external_url`, `author` | `project`, `user` |
| `Location` | `PascalCase` | `[]` | `city`, `country`, `address_label`, `timezone` | `user`, `global` |
| `Event` | `PascalCase` | `[]` | `event_kind`, `scheduled_start`, `scheduled_end` | `user`, `project` |
| `Topic` | `PascalCase` | `[]` | `domain` | `global`, `user`, `project` |
| `PreferenceDomain` | `PascalCase` | `domain_key` | `description` | `user`, `agent_private` |

### 3.2 Baseline Fact Predicates (14 Core Predicates)
| `predicate` | Subject Types | Object Types (`NULL` = Attribute) | Cardinality Mode | Notes |
|---|---|---|---|---|
| `PREFERS` | `Person` | `Topic`, `System`, `PreferenceDomain`, or `NULL` | `multi_active` (or `single_active` per key) | Personal/workflow preferences |
| `WORKS_AT` | `Person` | `Organization` | `multi_active` | Employment / affiliation |
| `WORKS_ON` | `Person` | `Project` | `multi_active` | Project participation |
| `OWNS` | `Person`, `Organization` | `Project`, `System`, `DocumentArtifact` | `multi_active` | Ownership / stewardship |
| `DECIDED` | `Project`, `Person` | `Decision` | `multi_active` | Links project/owner to architectural or personal decision |
| `USES_TECHNOLOGY` | `Project`, `System` | `System`, `Topic` | `multi_active` | Tech stack / tool dependency |
| `DEPENDS_ON` | `Project`, `System`, `Decision` | `Project`, `System`, `Decision` | `multi_active` | Upstream dependency |
| `HAS_MILESTONE_DATE` | `Project`, `Event`, `Decision` | `NULL` (`value_json: {"date": ...}`) | `single_active` | Auto-triggers temporal supersession when date moves |
| `HAS_STATUS` | `Project`, `Decision`, `System` | `NULL` (`value_json: {"state": ...}`) | `single_active` | Exclusive status at any instant |
| `LOCATED_IN` | `Person`, `Organization`, `System` | `Location` | `single_active` | Primary physical/network location |
| `CONTACTS_VIA` | `Person`, `Organization` | `NULL` (`value_json: {"channel", "handle"}`) | `multi_active` | Email/handle facts |
| `HOSTED_ON` | `System` | `System` | `single_active` | e.g., `(oMLX)-[:HOSTED_ON]->(Mac mini 16GB)` |
| `RELATED_TO` | `*` | `*` | `multi_active` | Safe fallback predicate when specific predicate is unmapped |
| `HAS_ATTRIBUTE` | `*` | `NULL` | `multi_active` | Safe fallback for typed key-value attributes |

---

## 4. Flexible Type Registry (`memory_meta.db`)

Dynamic type introduction is governed by `type_registry` inside `memory_meta.db`:

```sql
CREATE TABLE type_registry (
    kind                    TEXT NOT NULL CHECK (kind IN ('entity_type', 'predicate')),
    name                    TEXT NOT NULL,                 -- PascalCase for entity_type; UPPER_SNAKE_CASE for predicate
    version                 INTEGER NOT NULL DEFAULT 1,
    status                  TEXT NOT NULL CHECK (status IN ('active', 'proposed', 'deprecated', 'rejected')),
    origin                  TEXT NOT NULL CHECK (origin IN ('builtin', 'user_defined', 'llm_proposed')),
    description             TEXT NOT NULL,
    json_schema             TEXT NOT NULL DEFAULT '{}',    -- JSON Schema Draft 2020-12 for properties_json or value_json
    allowed_subject_types   TEXT NOT NULL DEFAULT '["*"]', -- JSON array (predicates only)
    allowed_object_types    TEXT NOT NULL DEFAULT '["*"]', -- JSON array; includes "VALUE" if attribute-only
    cardinality_mode        TEXT NOT NULL DEFAULT 'multi_active' CHECK (cardinality_mode IN ('single_active', 'multi_active')),
    created_at              TEXT NOT NULL,
    updated_at              TEXT NOT NULL,
    PRIMARY KEY (kind, name)
);
```

### Governance Rules (Preventing Uncontrolled LLM Schema Sprawl)
1. **Strict Naming Regex:**
   - `entity_type`: `^[A-Z][a-zA-Z0-9]{2,47}$` (`PascalCase`, singular noun, e.g., `Vehicle`, `Medication`, `ContainerHost`).
   - `predicate`: `^[A-Z][A-Z0-9_]{2,63}$` (`UPPER_SNAKE_CASE` verb phrase, e.g., `TAKES_DOSAGE`, `ROUTES_TRAFFIC_TO`).
2. **LLM Cannot Directly Activate New Types:**
   - If `KnowledgeExtractionEngine` encounters a domain concept not covered by `active` types:
     1. First checks synonym aliases against existing active types (e.g., `Company` -> mapped to `Organization`; `EMPLOYED_BY` -> `WORKS_AT`).
     2. If genuinely novel, inserts/increments a **`status = 'proposed'`, `origin = 'llm_proposed'`** row in `type_registry` **without** failing capture!
     3. Meanwhile, persists the immediate memory safely using the closest parent/fallback active type (`Topic` / `System` + `HAS_ATTRIBUTE` / `RELATED_TO` with `"proposed_type": "Medication"` noted in `properties_json`), so **zero memory data is dropped while awaiting schema review**.
3. **User & Deterministic Promotion Policy:**
   - Users can explicitly create custom types (`origin = 'user_defined'`, immediately `active` after JSON Schema syntax check) or approve `proposed` LLM types via Console / Master.
   - Optional auto-promotion rule (disabled by default; user-configurable): never auto-promotes in `restricted`/`untrusted_input` flows.
4. **Versioning & Backward Compatibility:**
   - Updating a type's `json_schema` increments `version` and **must be additive-only** (newly added fields must be optional or carry defaults). Removing required constraints or narrowing types requires a new type name or explicit migration job.
   - Lazy read validation: existing `Entity`/`Fact` rows record `type_version`; if `Entity.type_version < registry.version`, defaults are applied cleanly on read and bumped on next write.

---

## 5. Representative Graph Records (Conceptual Snapshot)

```json
{
  "entities": [
    {
      "id": "ent_01JEF900A1B2C3D4E5F6G7H8J9",
      "entity_type": "Project",
      "canonical_name": "Butler v2",
      "normalized_key": "project:butler_v2",
      "aliases": ["Alberto V2", "Butler"],
      "summary": "Clean-slate local-first personal AI butler with Master-Child star topology.",
      "properties_json": "{\"slug\": \"butler-v2\", \"lifecycle_stage\": \"architecture_freeze\"}",
      "scope": "project",
      "owner_id": "butler-v2",
      "sensitivity": "standard",
      "status": "active",
      "type_version": 1
    },
    {
      "id": "ent_01JEF905K1L2M3N4P5Q6R7S8T9",
      "entity_type": "System",
      "canonical_name": "Mac mini 16GB (oMLX)",
      "normalized_key": "system:mac_mini_16gb_omlx",
      "aliases": ["oMLX Server", "Mac mini LLM Host"],
      "summary": "Dedicated Apple Silicon 16GB LAN host running oMLX OpenAI-compatible inference.",
      "properties_json": "{\"kind\": \"hardware\", \"os\": \"macOS\"}",
      "scope": "global",
      "owner_id": "system",
      "sensitivity": "standard",
      "status": "active",
      "type_version": 1
    }
  ],
  "fact": {
    "id": "fct_01JEF910V1W2X3Y4Z5A6B7C8D9",
    "predicate": "USES_TECHNOLOGY",
    "subject_id": "ent_01JEF900A1B2C3D4E5F6G7H8J9",
    "object_id": "ent_01JEF905K1L2M3N4P5Q6R7S8T9",
    "value_json": "",
    "statement": "Butler v2 uses Mac mini 16GB (oMLX) as its default local LLM and embedding inference host.",
    "valid_from": "2026-12-06T15:50:00Z",
    "valid_to": null,
    "recorded_at": "2026-12-06T15:54:00Z",
    "superseded_at": null,
    "status": "active",
    "confidence": 0.96,
    "source_tier": 2,
    "source_type": "markdown_doc",
    "source_ref": "doc_01JEF908DEC0MLX00000000001",
    "cardinality_mode": "multi_active",
    "scope": "project",
    "owner_id": "butler-v2",
    "sensitivity": "standard"
  }
}
```

---

## 6. Physical Schema Evolution Strategy

1. **Logical Type Evolution (99% of changes):** Handled entirely via `type_registry` updates in `memory_meta.db` — zero LadybugDB DDL changes.
2. **Physical Engine / Column Evolution (Rare Butler Platform Upgrades):**
   - Track physical graph schema version in `memory_meta.db` (`PRAGMA` / `meta` key `graph_physical_schema_version = 1`).
   - Minor column additions use LadybugDB `ALTER TABLE Entity ADD <col> <TYPE> DEFAULT <val>`.
   - Major LadybugDB storage format upgrades execute deterministically via `EXPORT DATABASE '/data/memory/staging/graph_export' (format='parquet')` on old version -> initialize fresh `knowledge.lbdb` -> `IMPORT DATABASE` -> atomic directory swap before resuming `DurableJobProcessor`.
