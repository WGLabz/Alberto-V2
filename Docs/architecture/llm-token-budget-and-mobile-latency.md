# LLM Token Budget, Mobile Latency & Embed Decisions

Authoritative developer notes capturing the decisions made to support tiny local models (e.g. 8K oMLX) alongside larger 32K–128K models, plus mobile WebView/voice invariants.

---

## 1. Per-Endpoint Token & Tool Budget (`TokenBudgetConfig`)

### Problem
Hardcoded `max_chars = 24_000` in `MCPClientManager` allowed large JSON tool payloads (e.g., IPLoom device lists) to expand to **~9,952 tokens**, crashing 8K local oMLX endpoints with `400 BadRequestError: Prompt too long`. Hardcoding a smaller global cap would penalize 32K–128K models.

### Decision
Store a typed `TokenBudgetConfig` per LLM endpoint inside the existing `llm_endpoints.extra_config_json["token_budget"]` column (**zero schema migration required**), defaulting to the exact tiny 8K oMLX values whenever unset.

- **Model:** [llm.py](../../backend/src/alberto/models/domain/llm.py) (`TokenBudgetConfig`, `resolve_token_budget`)
- **API:** `PUT /api/v1/llm-endpoints/{endpoint_id}/budget` (owner-only) in [core.py](../../backend/src/alberto/api/v1/core.py). Normal `POST /llm-endpoints` upserts preserve existing `token_budget` when omitted.
- **UI:** Dedicated **`Budget`** button on each LLM Endpoint card in [SettingsView.vue](../../ui/src/views/SettingsView.vue) opening the **`Token & Tool Budget`** modal with one-click presets (**`Tiny 8K (Default)`**, **`Medium 32K`**, **`Large 128K`**) and **`Reset defaults`**.

### Knobs & Presets
| Knob | Tiny 8K (Default) | Medium 32K | Large 128K | Where Wired |
| --- | --- | --- | --- | --- |
| `context_window` | `8192` | `32768` | `128000` | `worker/server.py` |
| `compact_ratio` | `0.75` | `0.80` | `0.85` | `worker/server.py` |
| `max_summary_chars` | `1800` | `4000` | `8000` | `worker/server.py` |
| `prior_tool_max_chars` | `400` | `1500` | `4000` | `worker/adapters.py` |
| `max_tool_result_chars` | `6000` | `28000` | `60000` | `worker/mcp_manager.py` |
| `tool_preview_chars` | `2800` | `8000` | `12000` | `worker/mcp_manager.py` |
| `deferred_tool_threshold` | `16` | `32` | `64` | `worker/mcp_manager.py` |
| `deferred_schema_bytes` | `16000` | `48000` | `96000` | `worker/mcp_manager.py` |
| `tool_desc_max_len` | `220` | `320` | `500` | `worker/mcp_manager.py` |
| `tool_timeout_sec` | `30.0` | `45.0` | `60.0` | `worker/mcp_manager.py` |
| `max_iterations_override` | `null` (agent default) | `null` | `null` | `worker/server.py` (`recursion_limit`) |

> **Zero data loss invariant:** When an MCP tool output exceeds `max_tool_result_chars`, the full raw payload is saved to `ToolScratchpad` and the worker receives a `tool_preview_chars` preview plus `read_tool_output(ref_id=..., offset=..., query=...)`.

### Local Gemma 12B Tool-Call Hardening
Small local models (e.g. `gemma-4-12B-it-qat-4bit` on 16 GB oMLX) occasionally emit raw `<|tool_call>call:name{...}<tool_call|>` tags as plain text or produce empty/malformed tool calls:
- **Specialists (`worker/adapters.py`):** `_PriorToolCompactionMiddleware` recovers flat `<|tool_call>` tags and normalizes deferred `invoke_tool` calls.
- **Master (`agents/butler/master_graph.py`):** Standalone nested-aware `_parse_gemma_master_tool_calls()` recovers both nested `delegate_to_specialists{subtasks:[...]}` and flat `manage_goals{...}` calls without circular imports. Empty replies with `invalid_tool_calls` (or unparseable `<|tool_call>`) trigger one non-thinking retry (`enable_thinking_context(False)`) before returning a clear retry message.
- **Streaming guard (`worker/server.py`):** `_ToolCallTagFilter` suppresses `<|tool_call>...<tool_call|>` blocks even when split across multiple token chunks, while streaming normal text token-by-token.
- **Delegation completeness (`master_graph.py`):** `synthesize()` strips injected `turn_context` from `"User request:"`, returns deterministic offline replies when zero specialists succeed (zero extra LLM hop), preserves single-bot pass-through when nothing was skipped, and forwards offline/unknown/over-limit (`> max_parallel_delegations`) notices into `MASTER_SYNTHESIS_PROMPT` when combining partial results.

---

## 2. Mobile Voice & Chat Latency Invariants

To minimize non-LLM turnaround delay on mobile:
- **STT end-of-speech wait:** Default `pauseFor` is `1500ms` (not `3s`) in [voice_service.dart](../../mobile/lib/features/voice/voice_service.dart).
- **Hub (Kokoro) TTS sentence prefetch:** `enqueueSpeech()` immediately starts synthesizing chunk `N+1` while chunk `N` plays, with safe `.catchError(...)` suppression on canceled prefetches.
- **Stable `VoiceService` singleton:** `voiceServiceProvider` uses `ref.listen` (never `ref.watch`) for `voiceEngineProvider` / `voiceIdProvider` / `voiceLocaleProvider` so changing voice never disposes `AudioPlayer` or resets speech rate/mute state. Always persist `voiceLocale` alongside `voiceId`.
- **Non-blocking GPS:** `LocationService.getCurrentLocationIfAllowed()` returns cached `lastKnownPosition` immediately and refreshes GPS in the background (`500ms` cap only if no cached fix exists).
- **Tight turnaround:** Audio-focus delay is `150ms` (after speech) / `80ms` (idle); auto-loop restart delay is `120ms`; `cancelListening()` and `stopSpeaking()` run concurrently via `Future.wait`.

---

## 3. Mobile Embed Routes, Theme Sync & Navigation

- **Shared `/embed/*` routes** bypass `AppShell` (`route.meta.embed === true` in [App.vue](../../ui/src/App.vue)):
  - `/embed/village?ui=minimal&theme=<light|dark>#access=...&refresh=...`
  - `/embed/map?theme=<light|dark>#access=...&refresh=...`
  - `/embed/graph?theme=<light|dark>#access=...&refresh=...` ([GraphEmbedView.vue](../../ui/src/views/GraphEmbedView.vue), with automatic offline fallback to native `graphview` in [memory_graph_embed_view.dart](../../mobile/lib/features/memory/memory_graph_embed_view.dart))
- **Live theme sync:** [ui.ts](../../ui/src/stores/ui.ts) reads `?theme=light|dark` on initial load and exposes `window.__albertoSetTheme(next)`. Mobile guards calls with `_lastPushedTheme` so it never spams the JS bridge on unrelated rebuilds.
- **Keep 3D WebView alive:** `router.dart` uses `StatefulShellRoute.indexedStack` (not `ShellRoute`) so switching bottom tabs never tears down or reloads the procedural Three.js Cyber City.
- **Fast 3D cold load:** Cyber City has **zero external `.glb`/texture assets**—it is 100% procedural JS. Always serve the production `ui/dist` bundle (`Hub serves Web UI` ON in mobile Settings) rather than unbundled Vite dev mode (`:5173`).
- **Movie View (full-screen):** Hides all app chrome & bottom nav bar via `villageMovieModeProvider`. `Village3DMap.vue` forwards `movie_shot` and `movie_mode` events over `AlbertoBridge`. In landscape orientation, captions sit **bottom-left** (compact) and audio controls sit **bottom-right**.

---

## 4. Developer Gotchas

1. **Modal bottom sheets:** Always use **`useRootNavigator: true`**, wrap content in **`SafeArea(top: false, ...)`**, and pop with **`Navigator.of(sheetCtx).pop()`** (never `Navigator.of(context).pop()`, which pops the underlying page route and leaves a black screen).
2. **UI tab & header consistency:** Use `AlbertoSegmentedControl` for all tab bars (never Material `SegmentedButton` or `TabBar`), and the compact `44px` header bar across screens.
3. **WebSocket reconnect backoff:** In `NotificationsWsClient`, always `await _channel!.ready;` inside `try/catch` and reset `_reconnectDelaySec = 2` only inside the `connected` frame handler—never right after `connect()`.
4. **Editable Python install path (Windows):** If routes appear to return `404`/`403` after restarting the Hub, verify which checkout Python imports:
   ```bash
   python -c "import alberto; print(alberto.__file__)"
   ```
   Re-bind if pointing to another clone with `pip install -e ./backend`.
