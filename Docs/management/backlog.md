# Alberto v2 — Product Backlog, Deferred Ideas & Active Risk Register

---

## 1. Active Pre-Code Validation & Risk Register

| ID | Item | Target Gate | Mitigation / Contingency | Status |
|---|---|---|---|---|
| `R-01` | Local Windows dev host uses system Python `3.13` + `pip` (no `uv` needed) and lacks `docker` daemon for live Linux UID `0600` container smoke test | `BKL-04` / Release | `BKL-04` (`PrivilegeBroker` + `infra/entrypoint.sh`) implemented & unit-tested; run live `docker compose up` UID `0600` smoke test on target Linux host or WSL2 Docker | Mitigated (Linux host check pending) |
| `R-02` | `M0-1`: Verify exact `LadybugDB` PyPI wheel (`real_ladybug`) & Parquet `EXPORT DATABASE` on Win11 + Linux | `P1-M0-01` | Verified on Win11 via `GraphRepository` + `memory-agent` test suite; SQLite recursive-CTE fallback retained | Verified (Win11) |
| `R-03` | `M0-2`: Verify Chroma `1.5.x` `PersistentClient` releases NTFS file handles on retired blue/green collection drop | `P1-M0-02` | Verified on Win11 NTFS via `VectorRepository` blue/green rebuild tests; `LanceDB` fallback documented | Verified |
| `R-04` | `M0-3` / `POC-3`: Benchmark remote 16 GB Mac mini **oMLX** `json_schema` latency & batch-32 `/v1/embeddings` throughput | `P0-03` / `P1-M0-03` | Verified live (`test_poc3_omlx.py` passing); tuned `max_parallel_delegations=2`, per-turn `enable_thinking`, tool compaction & deferred tool search (`P5-03`) | Verified |
| `R-05` | Mac mini sleep / LAN wake drops inference mid-day | Ops Setup | Set `sudo pmset -a sleep 0` on Mac mini + `3s` connect timeout & `INFERENCE_UNREACHABLE` badge in Hub | Open (Ops) |

---

## 2. Prioritized Product Backlog (Post-Core Enhancements)

### Priority `P1` — High-Value Near-Term Additions (Slot into Phase 1–3 Once Core Runs)
- [x] **`BKL-01` Built-In Provider Presets:** Turnkey Marketplace templates for Google Calendar, Gmail, GitHub, Notion, CalDAV/IMAP, and optional Home Assistant (`GET /api/v1/integrations/catalog` with `ETag`, `vault.db` secret isolation + `${KEY}` placeholder resolution, and Marketplace preset gallery/wizard).
- [x] **`BKL-02` Neural Reranker Option in `memory-agent`:** Optional hook calling Mac mini oMLX `POST /v1/rerank` on top-20 hybrid candidates (`OmlxRerankerProvider`, `ALBERTO_MEMORY_RERANK_ENABLED`, `GET/PUT /api/v1/memory/reranker/config`, graceful RRF fallback).
- [x] **`BKL-03` Worker Idle-Reap Mode:** Optional idle timeout (`ALBERTO_WORKER_IDLE_REAP_SEC`, default `300s` = 5 min + lazy cold-start sleep for specialists & minions) stopping idle specialist workers and waking them transparently on next A2A/chat request while showing `sleeping` (`zzz`) in Village UI.
- [x] **`BKL-04` Docker Compose / Linux Multi-UID Launcher Privilege Drop (`infra/`):** Minimal root-owned stdlib Unix-socket `PrivilegeBroker` (`alberto.launcher.priv_broker`, `SO_PEERCRED` UID `1001`-only) spawned by `infra/entrypoint.sh` that drops `alberto.hub` -> `1001` (`butler-control`), `memory-agent` -> `1002` (`butler-memory`), and specialist workers -> `1003` (`butler-worker`) with exact `0600`/`0700` isolation.
- [x] **`BKL-05` Scouts & Scheduled Workflows — Thinking Mode Policy:** Exposed per-scout / per-scheduled-job `thinking_mode` (`fast` / `butler` / `deep`, defaulting to `fast` / `enable_thinking=false`) via `0004_thinking_mode.sql`, Auto multi-bot routing from prompt, OOB `briefing-minion` (`format_briefing_html` + strict Python sanitizer, `publish_attention_item`, `send_push_alert`, `analyze_scout_prompt`), and dedicated Web + Flutter Attention Hub pages (`0005_attention_hub.sql`, `/api/v1/attention`).

### Priority `P2` — Deferred / Icebox (Explicitly Out of MVP Scope per YAGNI)
- [x] **`ICE-01` Native Background Mobile Push (`ntfy` / UnifiedPush / FCM):** Shipped in `P4-03` (`PushNotificationService`, `agent.alert` hook, `/api/v1/push/{status,test}`).
- [x] **`ICE-02` Server-Side `/api/v1/audio` STT & TTS (Local Whisper / Kokoro on Mac mini):** Shipped in `P4-03` (`/api/v1/audio/{status,transcriptions,speech}` OpenAI-compatible STT/TTS).
- [ ] **`ICE-03` Telegram Supergroup Forum Topics Mode:** Deferred — single bot with `/<alias>` slash prefixes ships first.
- [x] **`ICE-04` Multi-User Household Accounts:** Implemented `.env` primary `owner` (`usr_primary`) + household `adult`/`child` accounts in `auth.db` (`users`, `user_relationships`, `telegram_user_id`), `data/users/<id>/personality.md`, Python-enforced child isolation across agents/sessions/memory/WS/tasks, login & QR rate limiting, and Web/Flutter management UI.
- [ ] **`ICE-05` Cross-Integration Secondary Tool Sharing:** Deferred — strict 1-Integration-Instance = 1-Specialist-Agent (`ADR-012`) enforced by default.
- [ ] **`ICE-06` Remote External A2A Agents (`kind=a2a_remote`, formerly `P4-02`):** Deferred to post-Phase 8 — SSRF-guarded `/.well-known/agent-card.json` onboarding, periodic health polling, and `remote_untrusted` zone containment.
