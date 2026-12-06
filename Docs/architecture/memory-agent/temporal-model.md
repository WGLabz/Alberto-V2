# Memory Agent — Temporal Knowledge Model

**Authoritative Scope:** Bi-temporal data semantics (`valid_from`, `valid_to`, `recorded_at`, `superseded_at`), taxonomy of the 5 temporal/epistemic states, handling late-arriving facts and retroactive corrections, and canonical Cypher query patterns.
**Related Documents:** [data-model.md](./data-model.md), [graph-schema.md](./graph-schema.md), [capture-and-reconciliation.md](./capture-and-reconciliation.md), [retrieval-and-ranking.md](./retrieval-and-ranking.md)

---

## 1. Bi-Temporal Foundation

Real-world personal and project knowledge changes along **two orthogonal timelines**:

1. **Valid Time (`valid_from`, `valid_to`) — Reality Timeline:** When the fact was true in the real world.
2. **Transaction Time (`recorded_at`, `superseded_at`) — System Knowledge Timeline:** When Butler learned/recorded the fact, and when Butler replaced, retracted, or archived that belief.

| Temporal Column | Nullable? | Type | Meaning |
|---|---|---|---|
| `valid_from` | Nullable | UTC ISO-8601 / `TIMESTAMP` | Start of real-world validity (`NULL` = timeless or exact start date unknown, e.g. *"User speaks Tamil"*) |
| `valid_to` | Nullable | UTC ISO-8601 / `TIMESTAMP` | End of real-world validity (`NULL` = ongoing / open-ended `[valid_from, ∞)`) |
| `recorded_at` | **Required** | UTC ISO-8601 / `TIMESTAMP` | Exact system clock when `memory-agent` committed this `Fact` node (immutable) |
| `superseded_at` | Nullable | UTC ISO-8601 / `TIMESTAMP` | Exact system clock when another `Fact` superseded or retracted this `Fact` (`NULL` = current belief) |

> **Interval Convention:** Half-open intervals **`[valid_from, valid_to)`** — if Fact 1 ends `2026-06-01T00:00:00Z` and Fact 2 starts `2026-06-01T00:00:00Z`, there is zero instant overlap at midnight.
> **Validation Invariant:** Whenever both `valid_from` and `valid_to` are non-null, repository code enforces `valid_to >= valid_from`.

---

## 2. Distinguishing the Five Temporal & Epistemic Cases

A common defect in naive temporal graphs is conflating *"no longer true because the world changed"* with *"never true because Butler recorded a mistake."* Butler v2 separates all five states explicitly via `(status, valid_from, valid_to, superseded_at)` plus `[:SUPERSEDES]` / `[:CONFLICTS_WITH]` edges:

### Case 1 — Currently True Fact (`status = 'active'`)
- **Meaning:** Currently true in reality according to Butler's current best knowledge.
- **Fields:** `valid_from <= now` (or `NULL`), `valid_to IS NULL` (or `> now`), `superseded_at IS NULL`, `status = 'active'`.
- **Example:** *"User's primary inference server is Mac mini 16GB running oMLX (since 2026-12-06)."*

### Case 2 — Previously True Fact / Natural Historical Transition (`status = 'historical'` or `superseded`)
- **Meaning:** Was genuinely true in the past, and later changed in the real world. Both the old period and the new period remain historically true for their respective `valid_from..valid_to` windows!
- **Transition Rule:** When a single-valued predicate (e.g., `LIVES_IN`, `HAS_LAUNCH_DATE`, `PRIMARY_LLM_HOST`) changes in reality at time $T_{change}$:
  1. Prior `Fact A` has `valid_to` closed to $T_{change}$, `superseded_at = now`, and `status = 'historical'` (if it held over a real past period) or `'superseded'` (if a plan/decision was replaced before taking effect).
  2. New `Fact B` is inserted with `valid_from = T_{change}`, `valid_to = NULL`, `recorded_at = now`, `status = 'active'`.
  3. Edge `(Fact B)-[:SUPERSEDES {reason: "state_change", at: now}]->(Fact A)` is created.
- **Example:** Project launch date was originally scheduled for `2027-02-01` (`fct_01`, `status='superseded'`), then rescheduled on `2026-12-10` to `2027-02-15` (`fct_02`, `status='active'`, `(fct_02)-[:SUPERSEDES]->(fct_01)`).

### Case 3 — Late-Recorded (Retroactive) Fact
- **Meaning:** Butler learns today (`recorded_at = 2026-12-06`) about something that happened months or years ago (`valid_from = 2024-03-01`, `valid_to = 2025-08-01`).
- **Fields:** `valid_from = 2024-03-01`, `valid_to = 2025-08-01`, `recorded_at = 2026-12-06`, `superseded_at = NULL`, `status = 'historical'`.
- **Why Bi-Temporality Matters:**
  - Real-world point-in-time query (*"Where did I work in June 2024?"*) matches `valid_from <= 2024-06-01 < valid_to` -> **returns this fact!**
  - System audit query (*"What did Butler know on 2026-11-01 when it gave that advice?"*) filters `recorded_at <= 2026-11-01` -> accurately shows Butler had not yet learned this fact on Nov 1!

### Case 4 — Explicit Correction of a Mistaken Fact (`status = 'retracted'`)
- **Meaning:** Prior `Fact A` was **factually wrong** when recorded (e.g., LLM misheard *"16 GB Mac mini"* as *"32 GB Mac Studio"*, or user says *"Correction: Sarah's email is `.io`, not `.com`"*).
- **Transition Rule (Never Treat Mistakes as Past Truth!):**
  1. Mistaken `Fact A` is marked **`status = 'retracted'`**, `superseded_at = now` (its original `valid_from` and `recorded_at` stay untouched for auditability, **not** rewritten as if it had been true until today!).
  2. Correcting `Fact B` is inserted with `source_tier = 1` (`user_explicit_correction`), `confidence = 0.99`, `valid_from` set to true start time (or `NULL`), `recorded_at = now`, `status = 'active'`.
  3. Edge `(Fact B)-[:SUPERSEDES {reason: "error_correction", at: now}]->(Fact A)` is created.
- **Crucial Query Guarantee:** Historical point-in-time queries (*"What RAM did my Mac mini have last week?"*) filter `status IN ['active', 'historical']` — excluding `'retracted'` so retracted errors are **never** reported as past reality, while audit queries (`include_retracted=true`) still show the full correction trail!

### Case 5 — Disputed or Uncertain Fact (`status = 'disputed'`)
- **Meaning:** Two sources assert incompatible values for an exclusive predicate and neither automatically dominates under the Source Reliability Hierarchy (e.g., two project documents list different budget caps, or an integration API disagrees with a recent note).
- **Transition Rule:**
  1. Existing `Fact A` remains `status = 'active'` (or transitions to `'disputed'` if equal tier); incoming `Fact B` is stored with `status = 'disputed'`.
  2. Symmetric/directed edge `(Fact B)-[:CONFLICTS_WITH {detected_at: now, conflict_type: "exclusive_value"}]->(Fact A)` is written.
  3. Retrieval surfaces **both** facts with provenance + conflict flag so Master can present the discrepancy transparently or ask the user to resolve it in 1 turn.

---

## 3. Concrete Walkthrough Timeline (Realistic Scenario)

| Event Time (UTC) | User / System Action | Resulting Graph Records |
|---|---|---|
| `2026-11-10` | User says in chat: *"We're using Chroma + SQLite FTS5 only for memory."* | `fct_100`: `(Butler v2, USES_MEMORY_BACKEND, "FTS5-only")` · `valid_from=2026-11-10`, `valid_to=NULL`, `recorded_at=2026-11-10`, `status='active'`, `source_tier=4` |
| `2026-12-06` | User finalizes new architecture: *"Butler v2 uses LadybugDB + Markdown + Chroma."* | `fct_100` updated: `valid_to=2026-12-06`, `superseded_at=2026-12-06`, `status='superseded'`<br/>`fct_200` inserted: `(Butler v2, USES_MEMORY_BACKEND, "LadybugDB+Markdown+Chroma")` · `valid_from=2026-12-06`, `valid_to=NULL`, `recorded_at=2026-12-06`, `status='active'`, `source_tier=2`<br/>Edge: `(fct_200)-[:SUPERSEDES {reason: "decision_evolved"}]->(fct_100)` |
| `2026-12-07` | User uploads Nov 2025 note mentioning: *"Alberto v1 ran PostgreSQL + pgvector from 2025-02 to 2026-10."* | `fct_205` inserted (late-arriving historical fact): `(Alberto v1, USES_MEMORY_BACKEND, "PostgreSQL+pgvector")` · `valid_from=2025-02-01`, `valid_to=2026-10-31`, `recorded_at=2026-12-07`, `status='historical'`, `source_tier=6` |
| `2026-12-08` | Specialist LLM infers (`source_tier=7`, `conf=0.55`): *"Butler v2 probably uses Neo4j."* | Contradicts `fct_200` (`source_tier=2`, `conf=0.95`). Tier 7 cannot supersede Tier 2 -> rejected from active truth (logged in `operation_journal` or stored as `retracted`/`rejected_candidate`; `fct_200` remains untouched!). |

---

## 4. Canonical Temporal Query Patterns (LadybugDB Cypher)

### 4.1 Current Truth Query (Default Retrieval)
Returns currently valid facts for an entity within authorized scopes:

```cypher
MATCH (e:Entity {id: $entity_id})<-[:ABOUT_SUBJECT]-(f:Fact)
WHERE f.scope IN $authorized_scopes
  AND (f.scope <> 'agent_private' OR f.owner_id = $caller_agent_id)
  AND f.status = 'active'
  AND (f.valid_from IS NULL OR f.valid_from <= $now)
  AND (f.valid_to IS NULL OR f.valid_to > $now)
OPTIONAL MATCH (f)-[:ABOUT_OBJECT]->(obj:Entity)
OPTIONAL MATCH (conflict:Fact {status: 'disputed'})-[:CONFLICTS_WITH]-(f)
RETURN f, obj, collect(conflict.id) AS disputed_fact_ids
ORDER BY f.confidence DESC, f.recorded_at DESC;
```

### 4.2 Current Truth + Supersession History ("What is our architecture decision and what did it replace?")
Traverses bounded `1..3` hops along `[:SUPERSEDES]` to return both the active decision and its prior lineage:

```cypher
MATCH (e:Entity {id: $entity_id})<-[:ABOUT_SUBJECT]-(curr:Fact {status: 'active'})
WHERE curr.scope IN $authorized_scopes
  AND curr.predicate = $predicate
OPTIONAL MATCH path = (curr)-[:SUPERSEDES*1..3]->(prev:Fact)
OPTIONAL MATCH (curr)-[:DOCUMENTED_IN]->(doc:Document)
RETURN curr, nodes(path) AS supersession_chain, doc.rel_path AS markdown_path;
```

### 4.3 Real-World Point-in-Time ("As-Of Reality Date $T_{valid}$")
Answers *"What was true on date $T_{valid}$?"* (includes late-recorded facts; excludes `'retracted'` errors):

```cypher
MATCH (e:Entity {id: $entity_id})<-[:ABOUT_SUBJECT]-(f:Fact)
WHERE f.scope IN $authorized_scopes
  AND f.status IN ['active', 'historical', 'superseded']
  AND (f.valid_from IS NULL OR f.valid_from <= $t_valid)
  AND (f.valid_to IS NULL OR f.valid_to > $t_valid)
RETURN f
ORDER BY f.valid_from DESC, f.recorded_at DESC;
```

### 4.4 Bi-Temporal Audit ("As-Of System Time $T_{tx}$ and Reality Time $T_{valid}$")
Answers *"What did Butler believe at timestamp $T_{tx}$ about date $T_{valid}$?"*:

```cypher
MATCH (e:Entity {id: $entity_id})<-[:ABOUT_SUBJECT]-(f:Fact)
WHERE f.scope IN $authorized_scopes
  AND f.recorded_at <= $t_tx
  AND (f.superseded_at IS NULL OR f.superseded_at > $t_tx)
  AND (f.valid_from IS NULL OR f.valid_from <= $t_valid)
  AND (f.valid_to IS NULL OR f.valid_to > $t_valid)
RETURN f;
```
