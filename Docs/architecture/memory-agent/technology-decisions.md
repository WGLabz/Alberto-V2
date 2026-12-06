# Memory Agent — Technology Validation & Selection Evidence

**Authoritative Scope:** Evidence-based technical evaluation of LadybugDB, Chroma, LangGraph, Deep Agents, SQLite, Pydantic v2, and Python filesystem watchers across licensing, OS compatibility, concurrency, backup, schema flexibility, and production limitations.
**Related Documents:** [README.md](./README.md), [adrs.md](./adrs.md), [implementation-roadmap.md](./implementation-roadmap.md), [ARCHITECTURE_FREEZE.md](./ARCHITECTURE_FREEZE.md)

---

## 1. Epistemic Classification Legend

Every claim in this document is explicitly tagged:
- **`[Verified]`** — Confirmed against official upstream documentation, GitHub repositories, or PyPI release metadata (as of late 2026).
- **`[Design Decision]`** — Architectural rule adopted by Butler v2 to satisfy product or operational constraints.
- **`[Recommendation]`** — Selected default where alternatives remain viable behind repository interfaces.
- **`[Assumption]`** — Explicit environment assumption stated transparently.
- **`[Open Validation Item]`** — Non-blocking runtime check gated by Phase `M0` POC before marking affected ADRs `Accepted`.

---

## 2. Candidate Evaluation Matrix

| Technology | Role | Version & License (`[Verified]`) | Windows Dev & Linux Prod (`[Verified]`) | Embedded Suitability & Concurrency (`[Verified]`) | Key Limitations & Architectural Mitigations | Verdict |
|---|---|---|---|---|---|---|
| **LadybugDB** (`LadybugDB/ladybug`) | Authoritative Structured & Bi-Temporal Graph DB | `v0.22.x` series (active community successor fork of KùzuDB) · **MIT License** | Precompiled wheels & CLI for Windows (`x86_64`), Linux (`x86_64`/`arm64`), macOS | Serverless in-process engine; single `lb.Database` handle per OS process + thread-safe `lb.Connection(db)`; ACID transactions; `CHECKPOINT` + `EXPORT/IMPORT DATABASE` (Parquet/CSV) | **1.** Single-process file lock -> isolated inside single `memory-agent` worker.<br/>**2.** Static Cypher `NODE/REL TABLE` DDL -> solved via 4-table Envelope Schema + SQLite `type_registry` ([graph-schema.md](./graph-schema.md)).<br/>**3.** Pre-1.0 (`0.22.x`) rapid releases -> pin exact lockfile + wrap behind `GraphRepository`. | **Selected (Conditional on Phase `M0-POC-1`)** |
| **Chroma** (`chromadb`) | Derived Semantic Vector Index | `1.5.x` (`1.5.9` stable series) · **Apache 2.0 License** | Cross-platform wheels for Windows, Linux, macOS (requires SQLite `>= 3.35`, bundled in Python 3.12+) | `chromadb.PersistentClient(path=...)` runs 100% embedded without external server | **1.** Multi-process writes unsafe -> isolated inside single `memory-agent` worker.<br/>**2.** Flat scalar `where` filters only -> integer epoch timestamps + `scope_key` string.<br/>**3.** Collection locked to 1 vector dimension -> blue/green versioned collection names.<br/>**4.** Default telemetry -> disabled via `Settings(anonymized_telemetry=False)`. | **Selected (Conditional on Phase `M0-POC-2`)** |
| **SQLite 3** (`aiosqlite` / stdlib `sqlite3`) | Durable Outbox, Operation Journal, Type Registry, Sync State, Tombstones | SQLite `3.45+` (bundled in Python 3.12+) · **Public Domain** | Universal first-class Windows & Linux support | Zero-ops embedded ACID file (`WAL` mode, `VACUUM INTO` hot online backup) | Single writer per DB file -> enforced by single `DurableJobProcessor` async loop (`0` multi-writer contention). | **Selected (`[Verified]` — Accepted)** |
| **LangGraph** (`langgraph` + `langchain-core`) | Memory Agent Orchestration Runtime | `langgraph 1.2.25` · **MIT License** | Pure Python, cross-platform | Compiles deterministic + LLM nodes (`StateGraph`), `RetryPolicy`, `AsyncSqliteSaver` | Avoid invoking LangGraph LLM loops on deterministic CRUD/read paths -> fast paths call `RetrievalEngine` / `RetentionManager` directly. | **Selected (`[Verified]` — Accepted)** |
| **Deep Agents** (`deepagents`) | Optional Complex Multi-Doc Synthesis Mode | `0.7.45` (pre-1.0) · **MIT License** | Pure Python | Compiles to `CompiledStateGraph`; supports `StateBackend` virtual scratchpad | High token overhead (~2–4k prompt tokens) & host-FS risk if misconfigured -> **disabled** for capture/CRUD/reconciliation; opt-in `StateBackend`-only for Phase `M4` deep synthesis; Deep Agents `/memories/` disabled. | **Restricted Opt-In Only (Phase `M4`)** |
| **Pydantic v2** (`pydantic`) | Wire Contracts, Frontmatter & Dynamic Type Validation | `v2.14.x` (supports Python `3.10`–`3.15`) · **MIT License** | Precompiled Rust `pydantic-core` wheels on Windows & Linux | Sub-millisecond schema validation + JSON Schema generation for `.with_structured_output(..., method="json_schema")` | None for this workload. | **Selected (`[Verified]` — Accepted)** |
| **`watchfiles`** (Rust `notify` bindings) | Markdown Filesystem Edit Watcher | Active PyPI release · **MIT License** | Native Win32 `ReadDirectoryChangesW` on Windows + `inotify` on Linux | Async generator (`awatch`) with built-in debounce/batching in ~2 MB binary wheel | Editor atomic-save (`rename` over target) emits delete+create bursts -> handled via `500ms` settle window + `doc_id` frontmatter tracking + boot SHA-256 delta scan. | **Selected (`[Recommendation]`)** |

---

## 3. Alternatives Evaluated & Why Rejected (Or Kept as Fallback)

### 3.1 Graph Storage Alternatives (Behind `GraphRepository`)
1. **Neo4j / Memgraph:** Rich Cypher, but requires a separate heavy JVM / C++ daemon container (`500 MB–2 GB+` RAM), violating §2.8 embedded single-deployment requirement. *Rejected for initial architecture.*
2. **NetworkX + JSON/Pickle persistence:** Zero native disk ACID, loads entire graph into Python heap RAM, slow property filtering at scale. *Rejected.*
3. **SQLite Recursive CTE Graph (`nodes` + `edges` + JSONB):** Rock-solid ACID and zero extra binary dependencies, **kept as our documented contingency fallback** if LadybugDB hits a blocking Windows/ARM64 wheel defect during Phase `M0-POC-1`. Slightly more verbose multi-hop path queries than Cypher.

### 3.2 Vector Storage Alternatives (Behind `VectorRepository`)
1. **Qdrant / Milvus / Weaviate Server:** Separate service container overhead violates §2.8 embedded requirement (note: Qdrant Python local mode uses SQLite/in-memory primarily for prototyping and warns against production scale without Qdrant server). *Rejected.*
2. **`sqlite-vec` / LanceDB:** Viable embedded alternatives (`LanceDB` embedded Rust arrow store is the cleanest contingency fallback if Chroma `1.5.x` exhibits Windows NTFS segment lock friction during `M0-POC-2`). Chroma `1.5.x` is preferred initially per §2.8 product alignment and mature scalar `where` filtering.

---

## 4. Explicit Open Validation Items (Phase `M0` Gate)

In accordance with §4 and §9 (*"Do not fabricate benchmarks, compatibility claims or capabilities"*):

1. **`[Open Validation Item M0-1]` LadybugDB PyPI Wheel & Artifact Pinning:** Historically, PyPI carried an unrelated building-physics package named `ladybug` (`ladybug-core`). Before writing application imports, Phase `M0` must verify the exact `pip` / `uv` package coordinate and SHA256 wheel hash from `github.com/LadybugDB/ladybug` (`ladybug` vs `real-ladybug` wheel index) on both Windows 11 dev and Debian/Ubuntu Python 3.12 container targets, plus confirm `EXPORT DATABASE` round-trip.
2. **`[Open Validation Item M0-2]` Chroma `1.5.x` NTFS Concurrent Read + Collection Drop Behavior:** Verify on Windows 11 development host that dropping a retired `g<N>` Chroma collection after blue/green cutover releases MMAP/file handles cleanly without `PermissionError: [WinError 32]`.
3. **`[Open Validation Item M0-3]` oMLX `/v1/embeddings` Model & Latency Measurement:** Benchmark actual batch-32 embedding latency and output vector normalization against the remote 16 GB Mac mini oMLX endpoint (`BAAI/bge-m3` vs `Qwen3-Embedding-0.6B`).
