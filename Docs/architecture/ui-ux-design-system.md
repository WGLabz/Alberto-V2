# Alberto v2 — Consistent UI & UX Design System (Web `ui/` & Flutter `mobile/`)

**Authoritative Scope:** Shared visual tokens, global CSS custom properties (`ui/src/styles/`), Flutter theme parity (`mobile/lib/shared/`), reusable base component contracts, 6-view responsive layouts, 3D Web / 2D Mobile Bot Village visual language, and deterministic interaction/error UX rules.
**Related Documents:** [system-architecture.md](./system-architecture.md), [api-v1-design.md](./api-v1-design.md), [../../ui/AGENTS.md](../../ui/AGENTS.md), [../../mobile/AGENTS.md](../../mobile/AGENTS.md)

---

## 1. Design Principles

1. **Calm, High-Signal Personal Control Room:** Information-dense without clutter — dark-mode default with clean light-mode parity, restrained accents, crisp hierarchy, and monospace rendering for tool arguments, JSON, and Markdown frontmatter.
2. **One Token System Across Web & Mobile:** Every color, spacing step, radius, font size, and status color is defined once as a semantic token. Web (`ui/`) consumes CSS custom properties (`var(--...)` in `ui/src/styles/variables.css`); Flutter (`mobile/`) mirrors the exact same token names in `ThemeExtension` (`mobile/lib/shared/theme.dart`).
3. **Reusable Primitives First:** Views (`ui/src/views/`, `mobile/lib/features/`) compose shared base primitives (`BaseButton`, `BaseCard`, `BaseBadge`, `BaseDrawer`, `BaseModal`, `ApprovalCard`) — never hand-rolling duplicate button styles, modal backdrops, or status pills.
4. **Trust & Transparency by Design:** High-risk HITL approvals always surface exact `tool_name` + formatted `tool_args` + countdown TTL; Memory search cards surface provenance (`source_tier`, timestamp) and unresolved conflicts unmistakably; Layer 1 platform prompt instructions always render read-only.

---

## 2. Canonical Design Tokens (`ui/src/styles/variables.css` <-> Flutter Theme)

### 2.1 Color & Surface Tokens (WCAG AA `>= 4.5:1` Text Contrast)

| Token (`CSS` / Flutter Key) | Dark Espresso Default | Light Paper (`[data-theme="light"]`) | Usage |
|---|---|---|---|
| `--bg-canvas` | `#161412` | `#FAF8F5` | App viewport & Village backdrop |
| `--bg-surface` | `#1E1B18` | `#FFFFFF` | Cards, sidebar, chat bubbles |
| `--bg-elevated` | `#282420` | `#F3EFEA` | Drawers, modals, hover states, dropdowns |
| `--border-subtle` | `#36312C` | `#E6DFD6` | 1px dividers, card outlines, input borders |
| `--border-strong` | `#49423B` | `#D4C9BC` | Hover borders, scrollbar thumbs |
| `--text-primary` | `#F2EDE7` | `#231F1D` | Headings, body copy, primary labels |
| `--text-secondary` | `#A49B91` | `#6E655D` | Timestamps, metadata, helper captions |
| `--accent-primary` | `#D97757` | `#C45B38` | Primary CTA, active nav, Master star-road pulse |
| `--accent-primary-hover` | `#E38A6C` | `#A8492A` | Hover/pressed state |
| `--status-online` | `#5FA878` | `#2F7A4D` | Bot `online`, healthy integration, synced memory |
| `--status-working` | `#6BA4D9` | `#2B6CB0` | Bot `working`, streaming SSE, packet in flight |
| `--status-approval` | `#E5A93B` | `#C27803` | `input_required` amber `!` badge, conflict warning |
| `--status-offline` | `#7E766E` | `#8C8278` | Bot `offline` (`zzz`), dormant/unconfigured |
| `--status-danger` | `#E06C65` | `#C53030` | Destructive tools, Deny button, error banners |
| `--text-on-accent` | `#FFFFFF` | `#FFFFFF` | Text on primary/danger solid buttons |
| `--text-on-approval` | `#1A1408` | `#1A1408` | High-contrast text on amber approval badges |

### 2.2 Typography, Spacing, Radii & Motion Tokens

- **Fonts:**
  - `--font-sans`: `'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif`
  - `--font-mono`: `'JetBrains Mono', 'Fira Code', ui-monospace, monospace` (used for tool args, ULIDs, `.md` frontmatter, cron expressions)
- **Type Scale:** `--text-xs: 0.75rem (12px)` · `--text-sm: 0.875rem (14px)` · `--text-base: 0.9375rem (15px)` · `--text-lg: 1.125rem (18px)` · `--text-xl: 1.375rem (22px)` · `--text-2xl: 1.75rem (28px)`
- **Spacing Scale (`4px` grid):** `--space-1: 4px`, `--space-2: 8px`, `--space-3: 12px`, `--space-4: 16px`, `--space-6: 24px`, `--space-8: 32px`, `--space-12: 48px`
- **Radii:** `--radius-sm: 6px` (badges, chips, inputs, floating HUD bars) · `--radius-md: 8px` (cards/buttons) · `--radius-lg: 12px` (modals/drawers) · `--radius-full: 9999px` (**strictly for circular dots/avatars/spinners only — never use full-rounded pill borders on badges, buttons, chips, or banners**).
- **Motion:** `--transition-fast: 120ms ease` · `--transition-base: 200ms ease` · Honor `@media (prefers-reduced-motion: reduce)` (disables Village packet/glow animations cleanly).
- **Z-Index Layers:** `--z-base: 1` · `--z-sticky: 20` · `--z-drawer: 40` · `--z-modal: 60` · `--z-toast: 80`

---

## 3. Reusable Base Component Contract (`ui/src/components/base/` & `mobile/lib/shared/`)

| Component | Standard Props / Variants | Behavioral Rules |
|---|---|---|
| **`BaseButton`** | `variant`: `primary` \| `secondary` \| `ghost` \| `danger` · `size`: `sm` \| `md` \| `lg` · `loading`, `disabled` | Minimum `44px` tap target on Mobile; disabled automatically while `loading=true` to prevent double submits |
| **`BaseCard`** | `elevated`, `interactive`, `padding` (`sm`\|`md`\|`lg`) | Consistent `1px solid var(--border-subtle)` + `var(--radius-md)` |
| **`BaseBadge`** | `tone`: `online` \| `working` \| `approval` \| `offline` \| `danger` \| `neutral` | Single source of truth for agent states, permission classes (`read`/`write`/`destructive`), and memory sync states |
| **`BaseDrawer` / Sheet** | `open`, `title`, `width` (Web right slide-over `420px`; Mobile `DraggableScrollableSheet`) | `Esc` or scrim click dismisses cleanly |
| **`BaseModal`** | `open`, `title`, `destructive` | Focus-trapped; destructive confirmations require explicit action label (e.g., *"Disconnect Gmail — Work"*, never generic *"OK"*) |
| **`BaseInput` / `BaseSelect`** | `label`, `error`, `hint`, `monospace` | Consistent inline validation errors; never browser-default alert popups |
| **`ApprovalCard`** | `approval` (`tool_name`, `tool_args`, `expires_at`, `agent_id`) | Prominent amber left border (`--status-approval`), collapsible JSON args in `--font-mono`, live TTL countdown, 1-click **Approve** / **Deny** (`Idempotency-Key` attached) |
| **`MarkdownViewer`** | `content`, `editable`, `ifMatchHash` | Sanitized rendering (`DOMPurify` on Web; `flutter_markdown` on Mobile); `409 Conflict` opens side-by-side diff banner |

---

## 4. App Shell, Compact Layout & Login Flow

### 4.1 Compact Web App Shell (`ui/`)
- **Top App Bar (`48px` fixed height, `--z-sticky`):** Left: sidebar collapse/expand toggle + current view title. Right: live Mesh Hub / Mac mini oMLX status dot, pending HITL approval counter pill, **Light / Dark theme toggle** (`[data-theme]`, persisted in `localStorage`), **Pair Mobile (QR)** button, and Logout button.
- **Left Sidebar (Collapsed by Default, Expandable):**
  - **Collapsed (`56px` icon rail — default):** Crisp `20px` Lucide icons + tooltips + active indicator bar (`HQ & Village`, `Marketplace`, `Approvals`, `Memory`, `Tool Shed`, and **bottom-pinned `Settings`**). Maximizes canvas space for the 3D Agents Village and Chat.
  - **Expanded (`220px`):** Smooth `var(--transition-base)` transition showing icons + labels; state persisted in `localStorage`.
- **Compact Density:** Default card padding `12px` (`--space-3`), table row height `36px`, tight `8px`–`12px` gaps — zero wasted whitespace.

### 4.2 Login Page & Household Multi-User Flow
- **No Public Self-Registration:** Primary `owner` (`usr_primary`) credentials are configured in root `.env` (`ALBERTO_AUTH_USERNAME` + `ALBERTO_AUTH_PASSWORD`). The `owner` manages household `adult` and `child` person accounts (create, role, password reset, deactivation, relationships, `personality.md`, and per-person QR pairing) from **Settings → People**.
- **Compact Centered Login Card:** Clean centered `BaseCard` (`max-width: 360px`) with Username + Password inputs for any active household account, inline error state (including `RATE_LIMITED`), and Light/Dark theme toggle in the corner.
- **Role-Aware Shell & Settings:** All users can edit their own profile and `personality.md` (**Settings → My Profile**; non-owners can also change their own password). `child` accounts hide `Approvals` navigation and owner-only Settings controls. Logout revokes the server-side `client_sessions` record.
- **Mobile (`mobile/`):** Supports direct household login, 1-scan QR pairing (with manual code fallback), active device session revocation, and Owner household management.

---

## 5. Unified HQ & Web / Mobile Parity Matrix

| View | Web (`ui/` — Desktop `>=1024px`) | Flutter Mobile (`mobile/` — Phone) |
|---|---|---|
| **1. Alberto HQ (`/`, Chat + Bot Village Split Pane)** | Unified side-by-side workspace with `12px` drag-to-resize splitter (`localStorage` persisted): **Left:** Chat Workspace (collapsed-by-default Chat History, custom themed Agent dropdown excluding Minions, message queueing while streaming, per-message Copy, hover `tok/s` telemetry popover, inline HITL **Approve/Deny** buttons, composer-integrated Send/Stop + `/api/v1/files`). **Right:** Interactive lazy-loaded **Three.js 3D Agents Village** (`Village3DMap.vue`, single-row frosted `City \| Office \| Master \| Zones ▾ \| Tour` camera bar, real-time clock sky cycle, follow-cam, `localStorage` story persistence, and **Hide 3D / Eco Mode** 0% GPU roster). | WebView 3D Village + native SSE Chat with duplicate-safe catch-up, native mic dictation, **Voice Orb**, and full-screen **Voice City** (`CityVoiceScreen`) with real-time streaming sentence-by-sentence TTS |
| **2. Marketplace (`/marketplace`)** | Dedicated MCP integration onboarding & Provisioning Wizard with **Belongs to** household member selector, inline collapsible Google OAuth setup guide + **Sign in with Google** PKCE flow (Calendar, Gmail, Drive) & built-in stdio presets (OpenRouteService) | Stacked integration list + stepper wizard |
| **3. Approvals (`/approvals`) & Schedules (`/schedules`)** | **Approvals:** Segmented **`Pending` \| `History`** tabs with anti-TOCTOU `ApprovalCard`s + resolved audit history (plus inline Approve/Deny in Chat). **Schedules:** Segmented **`Scouts` \| `Cron Jobs`** tabs. | Segmented tabs (`Approvals` with badge count, `Schedules`, `Activity`); pull-to-refresh + live WS updates |
| **4. Memory Vault & Graph (`/memory`)** | Obsidian-style 3-pane workspace: **Left:** live hybrid search + Notes tree + Entities tree. **Center:** `Graph` (dark/light themed `@vue-flow/controls`, spacious non-overlapping entity nodes, type filter chips, floating bottom bi-temporal timeline scrubber) \| `Note` (optimistic-locked Markdown editor) \| `Facts` (ledger + Remember Fact + Forget/Tombstone) \| `Vectors` (embedding model/dims, fallback flag, clickable source links). **Right:** Entity timeline inspector / Vault overview & Rebuild Vector Index. | Search + filter chips + entity timeline & bi-temporal scrubber + clean Markdown viewer/editor |
| **5. Tool Shed (`/helpers`)** | Segmented **`JS Helpers` \| `MCP Tools`** tabs: zero-permission Deno JS helper studio + centralized **MCP Tools** registry (`GET/PATCH /api/v1/tools/mcp`) with per-integration filtering, `read`/`write`/`destructive` badges, and live **Enabled** / **HITL** toggles | Read-only helper runner / quick invoke |
| **6. Agents & Souls (`/agents`) & Settings (`/settings`)** | **Agents & Souls:** 3-pane editor (`soul.md`, `prompt.md`, `skills.md`, `LLM & Model`) with Town Planner chat and **Template Update Available → Update from Template** banner for shipped OOB provider templates. **Settings:** Constrained `980px` column for LLM Endpoints + Memory Embeddings + Household People/Profiles. | Model endpoint inspector, per-bot model dropdown & household management |

### 3D Agents Village (Web `ui/src/village3d/`) & Mobile 2D Parity Language
- **Performance & On-Demand Eco Mode:** Lazy-loaded procedural Three.js chunk (zero external 3D asset fetches, instanced foliage/lamps/stones, 2 scene lights total with emissive windows + additive glow decals). Auto-pauses when hidden/backgrounded, adapts between `60fps` (orbit/follow/commute/packets) and eco `~24fps`, and offers a **Hide 3D / Show 3D** toggle (`0%` GPU compact clickable roster).
- **Real-Time Sky, Evening/Night Contrast & Multi-Avenue Valley World:** Follows real local clock (`Dawn` / `Day` / `Dusk` / `Night`) with persisted manual sky-cycle preview, East-to-West sun arc + moon arc, stars, clouds, 16-peak sculpted alpine mountains, valley highway tunnels, road traffic (thinned at night), and wildlife. Evening (`dusk`) glows at peak warmth across shops, cafés, Family Residence, and Office HQ; at `night`, daytime shops, sleeping homes, and empty Office HQ power down while streetlamps stay bright.
- **Spatial Hierarchy, 25 Venues & Dedicated Footpaths:** Tiered homes (Master Manor -> Bot Cottages -> Minion Pods -> Scout Town) + **East Outskirts Office Campus** + **Tool Shed Workshop** + **25 visitable venues** spanning Downtown and spacious outer districts (`zen_garden`, `rooftop_observatory`, `cyber_gym`, `music_plaza`, `river_pier`, `tech_coffee_lab`, `central_park`, `memory_library`, `art_gallery`, `artisan_quarter`, plus original landmarks). Twin Main Boulevard stone footpaths (`z = ±2.12`) separate all walking agents, residents, helpers, and couriers from asphalt vehicle lanes (`VehicleManager` bikes/scooters + cars), guarded by solid-building/water collision detours, active wall-escape re-routing, and automated spatial invariant tests (`tests/ui/unit/cybercity_layout_invariants.spec.ts`).
- **Live Agent & Resident Visual States (Consistent Across 3D Web & 2D Mobile):**
  - **Online (Awake & Idle):** Home window lights ON; humanoid agents (matured Master, adult Bots, kid Minions) stroll footpaths, visit venues (with per-venue spot reservation and time-of-day labels), or ride bikes/scooters on asphalt lanes.
  - **Working / Routing:** Agent immediately drops idle activities (or wakes from nighttime sleep), commutes along roads into Central Office HQ desks (lighting up Office HQ at night), radar/hologram revs up, and glowing 3D parabolic packet orbs fly strictly while `mesh.message_routed` is active (never direct Bot-to-Bot!).
  - **Minion (Background LLM Worker):** Small kid silhouette with backpack/cap, `MINION` badge, no direct Chat (Inspect & Model Switcher only); wakes on demand and commutes when invoked.
  - **Input Required (HITL):** Pulsing amber diamond beacon (`--status-approval`) above the agent.
  - **Sleeping / Offline & Natural Nighttime Sleep:** Home window lights OFF with floating `zZZ` over the roof; character tucks inside. At `night`, `early_bird` and `day_walker` agents plus household residents naturally sleep at home unless actively working/chatting, while `night_owl` agents stay awake for late-night venues.
- **Camera & Navigation Controls:** Smooth cubic-eased `City`, `Office`, `Master`, `Zones ▾` (including outer districts & residents), and `Tour` camera presets; single-clicking any agent or household user avatar (with hover ring + glass-wall priority raycasting) smoothly follows them in 3D (`Following <Name> ×` pill) without opening a side drawer.

---

## 6. Interaction, Loading, Empty & Error States

1. **No Blank Spinners:** Any fetch `> 200ms` displays a structural skeleton matching the card/list layout. Empty states explain the exact next action (e.g., *"No integrations connected yet — Open Marketplace"*).
2. **Streaming & Mobile Resume UX:**
   - Sending a message appends the user bubble optimistically and displays a **Stop** button (`POST /api/v1/tasks/{id}/cancel`) while SSE streams tokens + tool-call progress pills (`Calling tasks_list...`).
   - If the phone locks or switches Wi-Fi <-> Home VPN, a subtle `"Reconnecting & syncing..."` top bar appears while `/api/v1/bootstrap` + `?after_id=` catches up without losing the user's draft input.
3. **Deterministic `/api/v1` Error Mapping (Never Raw Stack Traces):**
   - `INFERENCE_UNREACHABLE` -> *"Mac mini oMLX server is unreachable. Check LAN/power or switch this bot's LLM endpoint."* + **Retry** button.
   - `AGENT_OFFLINE` -> *"Specialist is offline."* + **Start Bot** button.
   - `APPROVAL_EXPIRED` / `APPROVAL_HASH_MISMATCH` -> *"Approval expired or changed — ask Butler to retry if still needed."*
   - `CONFLICT_HASH_MISMATCH` (`409`) -> *"Markdown file changed on disk while you were editing."* + **Reload Disk Version / Keep My Copy** actions.
4. **Navigation & Accessibility:**
   - Web supports `Ctrl/Cmd + K` quick switcher (jump to any Bot chat, Approval, or Memory search) and `Esc` to close drawers/modals.
   - Mobile uses a 4-item bottom navigation bar (`Village`, `Chat`, `Approvals/Tasks`, `Memory/More`) with `>= 44x44pt` touch targets.
