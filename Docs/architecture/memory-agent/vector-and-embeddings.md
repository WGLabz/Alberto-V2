# Memory Agent — Vector & Embedding Architecture

**Authoritative Scope:** Validation and operational configuration of Chroma (`1.5.x` `PersistentClient`), decoupled `EmbeddingProvider` abstraction, multilingual & dimension strategy, section-aware Markdown + Fact chunking, scalar metadata filter contract, and zero-downtime blue/green re-indexing.
**Related Documents:** [README.md](./README.md), [data-model.md](./data-model.md), [retrieval-and-ranking.md](./retrieval-and-ranking.md), [technology-decisions.md](./technology-decisions.md)

---

## 1. Derived-Data Invariant

> **Chroma is strictly a disposable, derived semantic index — never a source of truth.**
> Every vector record carries a deterministic primary ID (`vec_id`) pointing back to an authoritative `Fact` (`fct_*`), `Entity` (`ent_*`), or Markdown section (`doc_*#chunk_<N>`). Deleting `/data/memory/index/chroma/` loses **zero** authoritative knowledge and can be rebuilt offline or in the background at any time.

---

## 2. Chroma `1.5.x` Embedded Validation & Hardening

`VectorRepository` embeds Chroma locally inside the single `memory-agent` process:

```python
import chromadb
from chromadb.config import Settings

client = chromadb.PersistentClient(
    path="/data/memory/index/chroma",
    settings=Settings(
        anonymized_telemetry=False,   # Mandatory privacy lock: zero outbound PostHog/telemetry calls
        allow_reset=False,            # Prevent accidental global reset; migrations use versioned collections
    ),
)
```

### Operational Constraints & Mitigations (`[Verified]`)
1. **Single-Process Access Only:** Chroma `PersistentClient` uses SQLite (`chroma.sqlite3` requiring SQLite `>= 3.35`, satisfied by Python 3.12+ standard distributions) plus local HNSW segment directories. Opening the same path across multiple OS processes risks segment lock contention or corruption. **Mitigation:** Only the `memory-agent` worker opens `/data/memory/index/chroma`; all writes serialize through `DurableJobProcessor`.
2. **Cosine Distance Space:** Collections are created with `metadata={"hnsw:space": "cosine"}` so raw Chroma distances $d \in [0, 2]$ convert cleanly to normalized cosine similarity $s = 1 - \frac{d}{2} \in [0, 1]$ (or $1 - d$ for unit-normalized embeddings, clamped to $[0, 1]$).
3. **Scalar-Only Metadata Filter Limitation:** Chroma `where` clauses accept only flat scalar types (`str`, `int`, `float`, `bool`) — arrays, nested objects, and `None` break range comparisons. **Mitigation:** All temporal bounds in Chroma metadata are stored as non-null integer UTC epoch seconds (`valid_from_epoch = 0` when open-start; `valid_to_epoch = 253402300799` [`9999-12-31T23:59:59Z`] when open-ended/ongoing).

---

## 3. Decoupled Embedding Model Architecture

Embedding model configuration is **strictly separated** from `memory-agent`'s LLM reasoning model configuration (`agent_runtime_configs`):

- Stored in `registry.db` (`llm_endpoints` + `memory_embedding_config` in `extra_config_json` / worker boot payload) and version-tracked in `memory_meta.db` (`index_generations`).
- Abstracted behind a minimal internal protocol:

```python
class EmbeddingProvider(Protocol):
    profile_id: str          # e.g. "omlx_bge_m3_1024"
    model_name: str          # e.g. "BAAI/bge-m3" or "nomic-embed-text-v1.5"
    dimensions: int          # e.g. 1024 or 768
    async def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    async def embed_query(self, query: str) -> list[float]: ...
```

### Supported Backends & Recommended Baseline
| Mode | Adapter | Recommended Model | Dimensions | Multilingual? | Fit in Butler v2 |
|---|---|---|---|---|---|
| **Primary Local (Split-Host LAN)** | `OpenAICompatibleEmbeddingProvider` -> Mac mini 16 GB **oMLX** `POST /v1/embeddings` | `BAAI/bge-m3` (4-bit/fp16 MLX) or `Qwen3-Embedding-0.6B` (`1024`-d) | `1024` | **Yes (100+ languages)** | **Default:** 0 MB RAM on Butler host, fast Apple Silicon Metal batching |
| **Fallback Local (Self-Contained CPU)** | `FastEmbedProvider` (ONNX Runtime CPU, optional extra) | `BAAI/bge-small-en-v1.5` (`384`-d) or `intfloat/multilingual-e5-small` (`384`-d) | `384` | Configurable | Offline fallback if no remote embedding server exists |
| **Optional Cloud** | `OpenAI` / `GoogleGenAI` embedding adapter | `text-embedding-3-small` (`1536`-d) / `gemini-embedding-001` | `768`–`1536` | Yes | Opt-in only (disabled by default for privacy) |

---

## 4. Chunking Strategy (Structure-Aware, Never Blind Fixed-Byte Slicing)

Three distinct record classes are embedded into the active Chroma collection:

1. **Markdown Narrative Chunks (`record_kind = "markdown_chunk"`):**
   - Split first along Markdown ATX headings (`#`, `##`, `###`), keeping fenced code blocks and tables intact.
   - Target chunk size: **`350`–`500` tokens** (hard ceiling `600` tokens) with **`64`-token semantic sentence overlap** only when a single heading section exceeds `600` tokens.
   - **Contextual Header Prefixing:** Before embedding, prepend `[Document: <title> | Section: <h1 > h2> | Scope: <scope>:<owner_id>]\n` to the chunk text so isolated paragraphs (*"We switched it to February 15"*) retain subject context in vector space!
   - Deterministic ID: `vec_doc_<doc_id>_c<chunk_idx>`.
2. **Structured Fact Statements (`record_kind = "fact"`):**
   - One vector per non-retracted, non-deleted `Fact` (`status IN ['active', 'historical', 'superseded', 'disputed']`).
   - Embedded text: `[<subject_name> (<subject_type>)] <statement>` (typically `15`–`60` tokens — zero sub-chunking).
   - Deterministic ID: `vec_fct_<fact_id>`.
3. **Entity Summaries (`record_kind = "entity"`):**
   - One vector per `active` `Entity`: `<canonical_name> (<entity_type>, aliases: <aliases>): <summary>`.
   - Deterministic ID: `vec_ent_<entity_id>`.

---

## 5. Canonical Chroma Vector Metadata Schema

Every item upserted into Chroma carries this flat scalar metadata dictionary so scope ACLs and temporal filters execute **inside Chroma before top-k truncation** (preventing post-filter recall starvation):

```json
{
  "record_kind": "markdown_chunk",
  "source_id": "doc_01JEF908DEC0MLX00000000001",
  "chunk_index": 1,
  "section_heading": "Decision & Rationale",
  "scope": "project",
  "owner_id": "butler-v2",
  "scope_key": "project:butler-v2",
  "sensitivity": "standard",
  "status": "active",
  "is_archived": false,
  "source_tier": 2,
  "confidence": 0.96,
  "valid_from_epoch": 1796572200,
  "valid_to_epoch": 253402300799,
  "recorded_at_epoch": 1796572440,
  "content_sha256": "8b4f1a9c..."
}
```

> **`scope_key` Pre-Filter Rule:** `VectorRepository` always injects `where={"$and": [{"scope_key": {"$in": authorized_scope_keys}}, ...]}` derived from the Hub-signed caller context. Cross-scope vectors can never leak into candidate lists.

---

## 6. Embedding Model Migration & Blue/Green Re-Indexing

Because vector spaces from different models (or dimensions) are mathematically incompatible, `VectorRepository` tracks collection generations in `memory_meta.db`:

```sql
CREATE TABLE index_generations (
    generation_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    collection_name   TEXT NOT NULL UNIQUE,   -- e.g. 'butler_mem__bge_m3__1024__g2'
    embedding_profile TEXT NOT NULL,
    model_name        TEXT NOT NULL,
    dimensions        INTEGER NOT NULL,
    status            TEXT NOT NULL CHECK (status IN ('building', 'active', 'retired', 'failed')),
    total_items       INTEGER NOT NULL DEFAULT 0,
    indexed_items     INTEGER NOT NULL DEFAULT 0,
    started_at        TEXT NOT NULL,
    activated_at      TEXT
);
```

### Zero-Downtime Rebuild / Model Swap Flow
1. Admin updates embedding model config or triggers `manage_indexes(action="rebuild")`.
2. `IndexManager` creates a new Chroma collection `butler_mem__<slug>__<dim>__g<N+1>` (`status = 'building'`). Queries continue reading `g<N>` (or fall back to Graph + Markdown keyword scan if `g<N>` is missing/corrupt).
3. Background job streams all non-tombstoned `Entity` + `Fact` records from LadybugDB and all `.md` files from `/data/memory/markdown/` (explicitly filtering against `deletion_tombstones`!), embeds in batches of `32`, and upserts into `g<N+1>`.
4. Any live writes arriving during the rebuild write to `g<N>` and append their `source_id` to a tiny delta set replayed onto `g<N+1>` before cutover.
5. Once caught up, `memory_meta.db` atomically flips `g<N+1>` to `status = 'active'` and `g<N>` to `retired`, then drops the old Chroma collection `g<N>`.
