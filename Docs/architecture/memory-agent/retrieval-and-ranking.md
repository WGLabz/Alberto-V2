# Memory Agent — Hybrid Retrieval & Explainable Ranking Architecture

**Authoritative Scope:** End-to-end query processing, server-side scope authorization, multi-backend candidate retrieval (LadybugDB + Chroma + Markdown), 6 intent-specific explainable ranking profiles, conflict surfacing, and bounded context assembly.
**Related Documents:** [README.md](./README.md), [temporal-model.md](./temporal-model.md), [vector-and-embeddings.md](./vector-and-embeddings.md), [capture-and-reconciliation.md](./capture-and-reconciliation.md)

---

## 1. Retrieval Pipeline Overview

Retrieval never dumps raw graph neighborhoods or unbounded vector hits into a prompt. Every retrieval executes a deterministic 7-stage pipeline inside `RetrievalEngine`:

### Diagram 4 — Hybrid Retrieval Lifecycle

```mermaid
flowchart TD
    REQ["1. Incoming Retrieval Request (A2A / Control API)"] --> AUTH["2. Verify Hub HMAC & Compute Authorized Scope Keys"]
    AUTH --> CLS["3. Deterministic Query Intent & Temporal Classifier"]

    CLS --> G_RET["4a. Graph Retrieval (LadybugDB) — Entity Match, Fact Lookup, 1..2 Hop Traversal & Lineage"]
    CLS --> V_RET["4b. Semantic Retrieval (Chroma) — Pre-Filtered by Authorized scope_key & Epoch Bounds"]
    CLS --> M_RET["4c. Markdown Section Fetch — Linked doc_ids & Exact Title/Tag Match"]

    G_RET --> DEDUPE["5. Canonical Deduplication & Provenance Hydration"]
    V_RET --> DEDUPE
    M_RET --> DEDUPE

    DEDUPE --> RANK["6. Intent-Specific Explainable Ranking (RRF + Calibrated Domain Multipliers)"]
    RANK --> PACK["7. Token-Budgeted Context Assembly (Active Truth + Rationale + History + Conflicts)"]
    PACK --> RESP["Structured MemoryContextResponse"]
```

---

## 2. Stage-by-Stage Specification

### Stage 1 & 2 — Trusted Scope Authorization (Hard Pre-Filter)
Before touching any index, `MemoryAPI` verifies `X-Butler-Memory-Context` and builds `authorized_scope_keys`:
- Requested scopes are intersected with caller's maximum permitted scopes:
  - `master` acting on user turn: allowed `global:system`, `user:<user_id>`, explicitly named `project:<slug>`, and (only when preparing context for specialist `X` or summarizing `X`) `agent_private:<X>`. **Never** grants `agent_private:<Y>` for an unrelated specialist!
  - `restricted` sensitivity records are excluded unless `include_restricted=True` is explicitly authorized on a direct user/Master turn (never forwarded into `untrusted_input` specialist contexts).

### Stage 3 — Query Intent & Temporal Window Classification
Classified deterministically via structured request parameters (`query_intent`, `as_of_valid_time`, `include_historical`) with fast regex/keyword fallback (zero LLM latency on standard lookups):

1. `direct_factual` — Specific current attribute/state (*"What port does oMLX run on?"*)
2. `historical_timeline` — Past states, changes, or `"as-of"` queries (*"What did our memory architecture replace?"*, *"Where did I work in 2024?"*)
3. `relationship_neighborhood` — Multi-entity connections (*"How is Sarah connected to the Q1 launch?"*)
4. `project_context` — Broad context hydration for a project (*"Bring me up to speed on Butler v2"*)
5. `preference_lookup` — Personal/workflow rules (*"How should emails to clients be formatted?"*)
6. `research_synthesis` — Deep multi-document synthesis across notes and decisions

### Stage 4 — Parallel Candidate Retrieval Across Three Backends
Executed concurrently (`asyncio.gather`, bounded caps per channel):
- **Graph Channel (`top 30` Facts + `1..2` hop Entities):**
  1. Match query entities via normalized key, alias prefix, or top-3 `Entity` vectors in Chroma.
  2. Fetch scoped `Fact` nodes (`status = 'active'` for current intents; `status IN ['active', 'historical', 'superseded', 'disputed']` for historical/audit intents).
  3. Expand `1` hop on `RELATED` edges (`2` hops max for `relationship_neighborhood`) — **hard fan-out cap of `25` neighbor edges per node** to prevent supernode blow-up.
  4. Attach `1..3` hop `[:SUPERSEDES]` lineage and any `[:CONFLICTS_WITH]` disputed peers.
- **Vector Channel (`top 30` Chroma hits):**
  - Query active Chroma collection with pre-filter `scope_key IN authorized_scope_keys` and temporal epoch filter (`valid_to_epoch > query_epoch` for current-truth queries).
- **Markdown Channel (`top 10` Documents/Sections):**
  - Resolve `DOCUMENTED_IN` links from matched Graph `Fact`s plus exact frontmatter `tags`/`title` matches, loading only the relevant heading sections (not entire multi-page files unless requested).

### Stage 5 — Canonical Deduplication & Conflict Preservation
- A `Fact` matched via both Graph traversal and Chroma (`vec_fct_<id>`) merges into **one candidate** recording both retrieval signals (`matched_channels = ["graph", "vector"]`).
- A Markdown chunk whose `fact_refs` overlap an already-selected `Fact` links as supporting narrative rationale rather than repeating the bare claim twice.
- **Conflict Preservation Invariant:** If an active `Fact` has an open `[:CONFLICTS_WITH]` edge to a `disputed` `Fact`, the disputed counterpart is **pinned alongside it** — ranking is never allowed to silently drop one side of an unresolved conflict!

---

## 3. Explainable Multi-Profile Ranking Model

### Why Not a Single Arbitrary Weighted Sum?
Raw cosine similarity from Chroma ($[0.65, 0.92]$) and graph hop counts ($1, 2$) are **uncalibrated across modalities** — a `0.4 * cosine + 0.3 * graph + ...` formula produces brittle scores whenever embedding models change.

### Two-Step Calibrated Ranking Formula
**Step A — Base Relevance Fusion via Reciprocal Rank Fusion (RRF, $k = 60$):**
Scale-invariant rank combination across Graph structural rank ($r_G$), Vector semantic rank ($r_V$), and Markdown heading/keyword rank ($r_M$):

$$\text{RRF}(c) = \sum_{m \in \text{matched}(c)} \frac{w_m(\text{intent})}{60 + r_m(c)}$$

**Step B — Bounded Epistemic & Temporal Quality Multiplier:**
Applied transparently to $\text{RRF}(c)$, where every factor has an explicit domain justification and bounded range $[0.5, 1.35]$ so metadata can break ties among relevant hits **without** promoting an irrelevant high-confidence fact above a relevant answer:

$$\text{FinalScore}(c) = \text{RRF}(c) \times \Phi_{\text{trust}}(c) \times \Phi_{\text{conf}}(c) \times \Phi_{\text{temp}}(c)$$

1. **Source Reliability Factor $\Phi_{\text{trust}} \in [0.75, 1.20]$:**
   $$\Phi_{\text{trust}} = 1.20 - 0.075 \times (\text{source\_tier} - 1)$$
   *Justification:* Explicit user corrections (Tier 1 -> `1.20x`) and user-approved Markdown (Tier 2 -> `1.125x`) outrank specialist summaries (Tier 5 -> `0.90x`) and unverified LLM inferences (Tier 7 -> `0.75x`) when answering the same question.
2. **Confidence Factor $\Phi_{\text{conf}} \in [0.70, 1.00]$:**
   $$\Phi_{\text{conf}} = 0.70 + 0.30 \times \text{confidence}$$
   *Justification:* Dampens low-confidence extractions without zeroing out tentative historical notes.
3. **Temporal & Recency Factor $\Phi_{\text{temp}}$:**
   - For **current-state intents** (`direct_factual`, `preference_lookup`, `project_context`): `active` facts receive $1.0 + 0.15 \times e^{-\Delta t_{\text{days}} / 90}$ (mild 90-day half-life recency tie-breaker); `superseded`/`historical` context items attached for lineage are scored separately in the `history` slot (`0.60x`) so superseded facts **never** outrank current truth.
   - For **`historical_timeline` intent**: recency decay is **disabled** ($\Phi_{\text{temp}} = 1.0$ for all facts matching the queried `valid_from..valid_to` window) so a 2024 fact is not penalized for being old!

### Intent-Specific Channel Weights $w_m(\text{intent})$

| Query Intent | $w_{\text{Graph}}$ | $w_{\text{Vector}}$ | $w_{\text{Markdown}}$ | Rationale for Profile |
|---|---|---|---|---|
| **`direct_factual`** | **`1.4`** | `1.0` | `0.8` | Exact entity-predicate facts in LadybugDB are most precise for concrete lookups |
| **`historical_timeline`** | **`1.5`** | `0.8` | `1.1` | Bi-temporal intervals & `[:SUPERSEDES]` chains live in Graph + `decisions/*.md` |
| **`relationship_neighborhood`** | **`1.6`** | `0.7` | `0.7` | Multi-hop connections depend primarily on `Entity <-> Fact <-> Entity` topology |
| **`project_context`** | `1.1` | `1.1` | **`1.3`** | Project overviews and architectural decisions in Markdown anchor structured milestones |
| **`preference_lookup`** | **`1.3`** | `1.0` | **`1.2`** | User preferences live in `PREFERS` facts and `users/<id>/preferences/*.md` |
| **`research_synthesis`** | `0.9` | **`1.4`** | **`1.4`** | Broad conceptual recall across long-form notes relies on semantic + section search |

Every returned item includes a machine- and human-readable `score_breakdown` (`rrf_score`, `matched_channels`, `trust_multiplier`, `conf_multiplier`, `temp_multiplier`, `final_score`) for deterministic debugging and UI explainability.

---

## 4. Bounded Context Construction (Anti-Bloat Contract)

`RetrievalEngine` packs ranked results into a strict token budget (`max_tokens`, default **`1,800` tokens** for specialist hydration, **`3,500` tokens** for deep Master/research queries):

1. **Primary Active Facts (`<= 40%` budget, max `15` facts):** Concise bullet per active fact + `[source_tier, valid_from, id]`.
2. **Disputed / Conflict Alerts (Mandatory if present, `<= 10%` budget):** Explicit side-by-side conflicting claims + provenance so Master never acts blindly on contested data.
3. **Narrative Rationale & Decision Excerpts (`<= 35%` budget, max `4` Markdown sections):** Relevant `Decision`/`Overview` sections explaining *why*.
4. **Historical Lineage (`<= 15%` budget, max `5` superseded facts):** Included automatically when active facts replaced prior decisions (`"Previously: X until YYYY-MM-DD, superseded because..."`) or expanded to `60%` budget on `historical_timeline` queries.
