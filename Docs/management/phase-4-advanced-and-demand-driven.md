# Phase 4 Tracker — Demand-Driven Advanced Capabilities

**Goal:** Introduce higher-order extensions only after Phases 0–3 are proven in daily personal use.
**Spec References:** [implementation-roadmap.md](../architecture/implementation-roadmap.md) · [memory-agent/implementation-roadmap.md](../architecture/memory-agent/implementation-roadmap.md)

---

## 4.1 Deterministic Helpers & External Mesh
- [x] **`P4-01` Sandboxed JS Helpers (`kind=function`):** `Deno` subprocess runner (`deno run --allow-none --no-remote`) with `2s` hard timeout & `64 MB` cap + shared `helpers-mcp` + Tool Shed UI editor.
- [ ] **`P4-02` *(Deferred -> Post-Phase 8 / `ICE-06`)* Remote External A2A Agents (`kind=a2a_remote`):** SSRF-guarded `/.well-known/agent-card.json` onboarding, periodic health polling, and `remote_untrusted` zone containment.

## 4.2 Memory Phase `M4` & Extended Channels
- [x] **`P4-M4-01` Interactive Knowledge Graph & Timeline Explorer:** Visual entity/relationship neighborhood & bi-temporal slider inside `ui/` and `mobile/`.
- [x] **`P4-M4-02` Opt-In Deep Knowledge Synthesis:** `StateBackend`-locked `deep_agent` synthesis workflow inside `memory-agent` (`DeepKnowledgeSynthesizer`, `POST /api/v1/memory/synthesize`, `/internal/memory/synthesize`, `memory-mcp` `synthesize_knowledge` tool) for large cross-project research compaction.
- [ ] **`P4-03` Additional Channels & Native Push/Voice (Optional):** WhatsApp non-LLM adapter (`/internal/channels/whatsapp/ingest`), optional FCM/ntfy background mobile push subscriber, and optional server-side `/api/v1/audio` (STT/TTS).
