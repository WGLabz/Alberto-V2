<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue';
import { useRoute } from 'vue-router';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import BaseCard from '@/components/base/BaseCard.vue';
import BaseDrawer from '@/components/base/BaseDrawer.vue';
import Village3DMap from '@/village3d/Village3DMap.vue';
import type { HelperSummary, MemoryLibraryStats, PostOfficeStats, SoulTraits } from '@/village3d/types';
import ChatView from '@/views/ChatView.vue';
import { useApi } from '@/composables/useApi';
import { useAuthStore, type UserInfo } from '@/stores/auth';
import { useUiStore } from '@/stores/ui';
import { embedHiddenParts } from '@/embed/useEmbedOptions';
import { useVillageWs, type VillageAgent } from '@/composables/useVillageWs';

interface LlmEndpoint {
  id: string;
  display_name: string;
  default_model: string;
}

const SPLIT_STORAGE_KEY = 'alberto_hq_split_pct_v1';

const route = useRoute();
const { request } = useApi();
const auth = useAuthStore();
const ui = useUiStore();
const hideChat = embedHiddenParts().includes('chat');
const isEmbed = window.location.pathname.startsWith('/embed/');
const ws = useVillageWs();

const agents = ref<VillageAgent[]>([]);
const residents = ref<UserInfo[]>([]);
const memoryStats = ref<MemoryLibraryStats>({ docs: 0, facts: 0, entities: 0, vectors: 0 });
const postOfficeStats = ref<PostOfficeStats>({ inbound: 0, outbound: 0 });
const selectedResident = ref<UserInfo | null>(null);
const villageMapRef = ref<{ focusFamilyCity: () => void } | null>(null);
const residentPersonality = ref('');
const helpers = ref<HelperSummary[]>([]);
const pendingAgentIds = ref<Set<string>>(new Set());
const endpoints = ref<LlmEndpoint[]>([]);
const models = ref<string[]>([]);
const selectedAgent = ref<VillageAgent | null>(null);
const activeChatAgentId = ref<string>(String(route.query.agent ?? 'master'));
const selectedEndpointId = ref('');
const selectedModel = ref('');
const promptMd = ref('');
const skillsMd = ref('');
const soulMd = ref('');
const soulTraits = ref<SoulTraits | null>(null);
const journalEntries = ref<string[]>([]);
const filesDir = ref('');
const fileTab = ref<'prompt' | 'skills' | 'soul' | 'journal'>('soul');
const loading = ref(true);
const saving = ref(false);

// Split-pane state (draggable vertical divider; double-click resets 50/50)
const savedSplit = Number(localStorage.getItem(SPLIT_STORAGE_KEY) || '46');
const chatWidthPct = ref<number>(
  Number.isFinite(savedSplit) ? Math.min(72, Math.max(26, savedSplit)) : 46,
);
const draggingSplit = ref(false);
const splitContainerEl = ref<HTMLElement | null>(null);

function startDragSplit() {
  draggingSplit.value = true;
}

function resetSplit() {
  chatWidthPct.value = 46;
  localStorage.setItem(SPLIT_STORAGE_KEY, '46');
}

function onPointerMove(ev: MouseEvent) {
  if (!draggingSplit.value || !splitContainerEl.value) return;
  const rect = splitContainerEl.value.getBoundingClientRect();
  const pct = ((ev.clientX - rect.left) / rect.width) * 100;
  chatWidthPct.value = Math.round(Math.min(72, Math.max(26, pct)));
}

function onPointerUp() {
  if (!draggingSplit.value) return;
  draggingSplit.value = false;
  localStorage.setItem(SPLIT_STORAGE_KEY, String(chatWidthPct.value));
}

function focusChatWith(agent: VillageAgent) {
  activeChatAgentId.value = agent.id;
}

async function loadMemoryStats() {
  try {
    const [docsRes, graphRes, vecRes] = await Promise.all([
      request<{ items: unknown[] }>('/api/v1/memory/documents').catch(() => ({ items: [] })),
      request<{ nodes?: unknown[]; facts?: unknown[] }>('/api/v1/memory/graph').catch(() => ({
        nodes: [],
        facts: [],
      })),
      auth.isOwner
        ? request<{ total_vectors?: number }>('/api/v1/memory/vectors?limit=1').catch(() => ({
            total_vectors: 0,
          }))
        : Promise.resolve({ total_vectors: 0 }),
    ]);
    memoryStats.value = {
      docs: docsRes.items?.length ?? 0,
      entities: graphRes.nodes?.length ?? 0,
      facts: graphRes.facts?.length ?? 0,
      vectors: vecRes.total_vectors ?? 0,
    };
  } catch {
    // Non-critical visual telemetry
  }
}

watch(
  () => ws.lastGraphPulseTs.value,
  () => {
    void loadMemoryStats();
  },
);

async function loadBootstrap() {
  loading.value = true;
  try {
    const [agentRes, boot, eps, helperRes] = await Promise.all([
      request<{ items: VillageAgent[] }>('/api/v1/agents'),
      request<{ pending_approvals: Array<{ agent_id: string }>; residents?: UserInfo[] }>(
        '/api/v1/bootstrap',
      ),
      request<{ items: LlmEndpoint[] }>('/api/v1/llm-endpoints'),
      request<{ items: HelperSummary[] }>('/api/v1/helpers').catch(() => ({ items: [] })),
    ]);
    agents.value = agentRes.items;
    residents.value =
      boot.residents && boot.residents.length > 0
        ? boot.residents
        : auth.currentUser
          ? [auth.currentUser]
          : [];
    helpers.value = helperRes.items ?? [];
    pendingAgentIds.value = new Set(boot.pending_approvals.map((a) => a.agent_id));
    endpoints.value = eps.items;
    void loadMemoryStats();
    if (eps.items.length > 0 && !selectedEndpointId.value) {
      selectedEndpointId.value = eps.items[0].id;
      selectedModel.value = eps.items[0].default_model;
    }
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    loading.value = false;
  }
}

async function openResidentDrawer(person: UserInfo) {
  villageMapRef.value?.focusFamilyCity();
  selectedAgent.value = null;
  selectedResident.value = person;
  residentPersonality.value = '';
  try {
    const res = await request<{ content: string }>(
      `/api/v1/users/${encodeURIComponent(person.id)}/personality`,
    );
    residentPersonality.value = res.content;
  } catch {
    residentPersonality.value = '';
  }
}

// Derive live agent statuses & pending HITL agents directly from WS (zero stale state)
const liveAgents = computed<VillageAgent[]>(() => {
  const base = ws.agents.value.length > 0 ? ws.agents.value : agents.value;
  return base.map((a) => ({
    ...a,
    status: ws.statusByAgentId.value[a.id] ?? a.status,
  }));
});

const livePendingAgentIds = computed<Set<string>>(() => {
  if (ws.connected.value) {
    return new Set(ws.pendingApprovals.value.map((a) => a.agent_id));
  }
  return pendingAgentIds.value;
});

const chattingUserId = computed<string | null>(() => {
  const activeAgent = liveAgents.value.find((a) => a.id === activeChatAgentId.value);
  if (!activeAgent || activeAgent.status !== 'working') return null;
  const hasTelegramPacket = Object.values(ws.activePackets.value).some(
    (pkt) => pkt.from === 'telegram-post' || pkt.to === 'telegram-post',
  );
  if (hasTelegramPacket) return null;
  return auth.currentUser?.id ?? null;
});

async function discoverModels(endpointId: string) {
  if (!endpointId) return;
  try {
    const res = await request<{ models: string[] }>(
      `/api/v1/llm-endpoints/${encodeURIComponent(endpointId)}/models`,
    );
    models.value = res.models;
    if (res.models.length > 0 && !res.models.includes(selectedModel.value)) {
      selectedModel.value = res.models[0];
    }
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function loadBotFiles(agentId: string) {
  try {
    const res = await request<{
      prompt_md: string;
      skills_md: string;
      soul_md?: string;
      soul?: SoulTraits;
      dir: string;
    }>(`/api/v1/agents/${encodeURIComponent(agentId)}/files`);
    promptMd.value = res.prompt_md;
    skillsMd.value = res.skills_md;
    soulMd.value = res.soul_md ?? '';
    soulTraits.value = res.soul ?? null;
    filesDir.value = res.dir;
    try {
      const j = await request<{ entries?: string[] }>(
        `/api/v1/agents/${encodeURIComponent(agentId)}/journal`,
      );
      journalEntries.value = j.entries ?? [];
    } catch {
      journalEntries.value = [];
    }
  } catch {
    promptMd.value = '';
    skillsMd.value = '';
    soulMd.value = '';
    soulTraits.value = null;
    journalEntries.value = [];
    filesDir.value = '';
  }
}

async function saveBotFiles() {
  if (!selectedAgent.value) return;
  saving.value = true;
  try {
    const res = await request<{ soul?: SoulTraits }>(
      `/api/v1/agents/${encodeURIComponent(selectedAgent.value.id)}/files`,
      {
        method: 'PUT',
        body: JSON.stringify({
          prompt_md: promptMd.value,
          skills_md: skillsMd.value,
          soul_md: soulMd.value,
        }),
      },
    );
    if (res?.soul) soulTraits.value = res.soul;
    ui.showToast(`Saved ${selectedAgent.value.id} soul.md, prompt.md & skills.md`, 'success');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    saving.value = false;
  }
}

function openDrawer(agent: VillageAgent) {
  selectedAgent.value = agent;
  if (agent.llm_endpoint_id) selectedEndpointId.value = agent.llm_endpoint_id;
  if (agent.model_name) selectedModel.value = agent.model_name;
  if (selectedEndpointId.value) void discoverModels(selectedEndpointId.value);
  void loadBotFiles(agent.id);
}

async function saveRuntime() {
  if (!selectedAgent.value) return;
  saving.value = true;
  try {
    await request(`/api/v1/agents/${encodeURIComponent(selectedAgent.value.id)}/runtime`, {
      method: 'PATCH',
      body: JSON.stringify({
        llm_endpoint_id: selectedEndpointId.value,
        model_name: selectedModel.value,
      }),
    });
    ui.showToast(`Updated ${selectedAgent.value.name} model`, 'success');
    await loadBootstrap();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    saving.value = false;
  }
}

async function runSelectedScout(dryRun: boolean) {
  if (!selectedAgent.value) return;
  saving.value = true;
  try {
    const res = await request<{ status: string; summary: string }>(
      `/api/v1/scouts/${encodeURIComponent(selectedAgent.value.id)}/test`,
      { method: 'POST', body: JSON.stringify({ dry_run: dryRun }) },
    );
    ui.showToast(
      `${dryRun ? '[Dry-Run] ' : ''}${res.status}: ${res.summary || 'Completed'}`,
      res.status === 'error' ? 'danger' : 'success',
    );
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    saving.value = false;
  }
}

async function restartBot() {
  if (!selectedAgent.value) return;
  saving.value = true;
  try {
    await request(`/api/v1/agents/${encodeURIComponent(selectedAgent.value.id)}/restart`, {
      method: 'POST',
    });
    ui.showToast(`Restarted ${selectedAgent.value.name}`, 'success');
    await loadBootstrap();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    saving.value = false;
  }
}

const badgeTone = computed(() => {
  const id = selectedAgent.value?.id;
  const st = (id ? ws.statusByAgentId.value[id] : undefined) ?? selectedAgent.value?.status;
  if (st === 'online') return 'online';
  if (st === 'working') return 'working';
  if (st === 'input_required') return 'approval';
  return 'offline';
});

onMounted(() => {
  void loadBootstrap();
  window.addEventListener('mousemove', onPointerMove);
  window.addEventListener('mouseup', onPointerUp);
});

onUnmounted(() => {
  window.removeEventListener('mousemove', onPointerMove);
  window.removeEventListener('mouseup', onPointerUp);
});
</script>

<template>
  <div
    ref="splitContainerEl"
    class="hq-split"
    :class="{ dragging: draggingSplit, embed: isEmbed }"
  >
    <!-- Left Pane: Chat Workspace -->
    <div
      v-if="!hideChat"
      class="pane chat-pane"
      :style="{ width: `${chatWidthPct}%`, flexShrink: 0 }"
    >
      <ChatView :selected-agent-id="activeChatAgentId" />
    </div>

    <!-- Sleek Draggable Splitter (double-click to reset) -->
    <div
      v-if="!hideChat"
      class="splitter"
      title="Drag to resize (double-click to reset)"
      @mousedown.prevent="startDragSplit"
      @dblclick="resetSplit"
    >
      <div class="drag-grip" />
    </div>

    <!-- Right Pane: Live Interactive Bot Village -->
    <div class="pane village-pane" style="position: relative">
      <div v-if="residents.length > 0" class="residents-hud" data-testid="cyber-city-residents">
        <button
          v-for="r in residents"
          :key="r.id"
          type="button"
          class="resident-pill"
          :title="`${r.display_name} (${r.relationship_label || r.role})`"
          @click="openResidentDrawer(r)"
        >
          <span
            class="resident-dot"
            :style="{ background: r.avatar_color || '#38bdf8' }"
          />
          <span>{{ r.display_name }}</span>
          <span class="resident-role">{{ r.relationship_label || r.role }}</span>
        </button>
      </div>
      <div v-if="loading" class="skeleton" style="width: 100%; height: 100%" />
      <Village3DMap
        v-else
        ref="villageMapRef"
        :agents="liveAgents"
        :helpers="helpers"
        :residents="residents"
        :chatting-user-id="chattingUserId"
        :memory-stats="memoryStats"
        :post-office-stats="postOfficeStats"
        :pending-agent-ids="livePendingAgentIds"
        :active-packets="ws.activePackets.value"
        @select="openDrawer"
        @chat="focusChatWith"
        @select-resident="(id) => { const r = residents.find((x) => x.id === id); if (r) void openResidentDrawer(r); }"
      />
    </div>

    <!-- Slide-over Resident Drawer -->
    <BaseDrawer
      :open="Boolean(selectedResident)"
      :title="selectedResident?.display_name ?? 'Resident'"
      @close="selectedResident = null"
    >
      <div v-if="selectedResident" class="stack">
        <div class="row-between">
          <code class="muted">@{{ selectedResident.username }}</code>
          <BaseBadge :tone="selectedResident.role === 'owner' ? 'online' : selectedResident.role === 'child' ? 'approval' : 'neutral'">
            {{ selectedResident.role }}
          </BaseBadge>
        </div>
        <BaseCard class="stack">
          <strong>Profile</strong>
          <div v-if="selectedResident.relationship_label" class="muted">Family Role: {{ selectedResident.relationship_label }}</div>
          <div v-if="selectedResident.school_or_work" class="muted">School / Work: {{ selectedResident.school_or_work }}</div>
          <div v-if="selectedResident.email" class="muted">Email: {{ selectedResident.email }}</div>
          <div v-if="selectedResident.dob" class="muted">DOB: {{ selectedResident.dob }}</div>
          <div v-if="selectedResident.notes" class="muted">{{ selectedResident.notes }}</div>
        </BaseCard>
        <BaseCard v-if="(selectedResident.relationships?.length ?? 0) > 0" class="stack">
          <strong>Relationships</strong>
          <div class="row" style="flex-wrap: wrap; gap: 6px">
            <BaseBadge v-for="rel in selectedResident.relationships" :key="rel.id" tone="neutral">
              {{ rel.relation_type }} {{ rel.related_display_name }}
            </BaseBadge>
          </div>
        </BaseCard>
        <BaseCard v-if="residentPersonality" class="stack">
          <strong>personality.md</strong>
          <pre class="mono" style="white-space: pre-wrap; font-size: 12px; margin: 0">{{ residentPersonality }}</pre>
        </BaseCard>
      </div>
    </BaseDrawer>

    <!-- Slide-over Villager Drawer -->
    <BaseDrawer
      :open="Boolean(selectedAgent)"
      :title="selectedAgent?.name ?? 'Villager'"
      @close="selectedAgent = null"
    >
      <div v-if="selectedAgent" class="stack">
        <div class="row-between">
          <span class="mono muted">{{ selectedAgent.id }}</span>
          <BaseBadge :tone="badgeTone">{{ selectedAgent.status }}</BaseBadge>
        </div>
        <p class="muted">{{ selectedAgent.summary || 'Specialist agent in Alberto star topology.' }}</p>

        <div v-if="selectedAgent.category === 'minion'" class="row">
          <BaseBadge tone="working">Background Minion · No Direct Chat</BaseBadge>
        </div>
        <div v-else-if="selectedAgent.category === 'soul_planner'" class="stack" style="gap: 8px">
          <div class="row">
            <BaseBadge tone="working">Town Planner · Chat exclusively on /souls</BaseBadge>
          </div>
          <div class="row">
            <BaseButton variant="primary" size="sm" @click="$router.push('/souls')">
              Open Souls &amp; Town Planner →
            </BaseButton>
          </div>
        </div>
        <div v-else-if="selectedAgent.category === 'scout'" class="stack" style="gap: 8px">
          <div class="row">
            <BaseBadge tone="working">Periodic Scout · No Direct Chat</BaseBadge>
          </div>
          <div class="row">
            <BaseButton size="sm" :loading="saving" @click="runSelectedScout(true)">
              Test (Dry-Run)
            </BaseButton>
            <BaseButton variant="primary" size="sm" :loading="saving" @click="runSelectedScout(false)">
              Run Live
            </BaseButton>
            <BaseButton size="sm" @click="$router.push('/schedules')">
              Manage in Schedules
            </BaseButton>
          </div>
        </div>
        <div v-else class="row">
          <BaseButton
            variant="primary"
            size="sm"
            @click="
              focusChatWith(selectedAgent);
              selectedAgent = null;
            "
          >
            Open in Chat
          </BaseButton>
          <BaseButton size="sm" :loading="saving" @click="restartBot">Restart Bot</BaseButton>
        </div>

        <BaseCard elevated class="stack">
          <strong>Per-Bot LLM Endpoint & Model</strong>
          <label class="stack" style="gap: 4px">
            <span class="muted">Endpoint</span>
            <select
              v-model="selectedEndpointId"
              class="select-input"
              @change="discoverModels(selectedEndpointId)"
            >
              <option v-for="ep in endpoints" :key="ep.id" :value="ep.id">
                {{ ep.display_name }} ({{ ep.id }})
              </option>
            </select>
          </label>
          <label class="stack" style="gap: 4px">
            <span class="muted">Model</span>
            <select v-model="selectedModel" class="select-input mono">
              <option v-if="models.length === 0 && selectedModel" :value="selectedModel">
                {{ selectedModel }}
              </option>
              <option v-for="m in models" :key="m" :value="m">{{ m }}</option>
            </select>
          </label>
          <BaseButton variant="primary" size="sm" :loading="saving" @click="saveRuntime">
            Save Model Binding
          </BaseButton>
        </BaseCard>

        <BaseCard elevated class="stack">
          <div class="row-between">
            <strong>Prompt &amp; Skills</strong>
            <div class="row" style="gap: 4px">
              <BaseButton
                size="sm"
                variant="ghost"
                @click="$router.push(`/souls?id=${encodeURIComponent(selectedAgent.id)}`)"
              >
                Edit Soul →
              </BaseButton>
              <BaseButton
                size="sm"
                :variant="fileTab === 'prompt' ? 'primary' : 'ghost'"
                @click="fileTab = 'prompt'"
              >
                prompt.md
              </BaseButton>
              <BaseButton
                size="sm"
                :variant="fileTab === 'skills' ? 'primary' : 'ghost'"
                @click="fileTab = 'skills'"
              >
                skills.md
              </BaseButton>
              <BaseButton
                size="sm"
                :variant="fileTab === 'journal' ? 'primary' : 'ghost'"
                @click="fileTab = 'journal'"
              >
                Journal
              </BaseButton>
            </div>
          </div>
          <div v-if="fileTab === 'soul' && soulTraits" class="row" style="gap: 6px; flex-wrap: wrap">
            <span
              class="mono"
              style="display: inline-flex; align-items: center; gap: 4px; font-size: 11px; padding: 2px 6px; border-radius: 999px; border: 1px solid var(--border)"
            >
              <i
                :style="{
                  width: '8px',
                  height: '8px',
                  borderRadius: '50%',
                  display: 'inline-block',
                  background: soulTraits.accent_color,
                }"
              />
              {{ soulTraits.archetype }}
            </span>
            <BaseBadge tone="neutral">{{ soulTraits.chronotype }}</BaseBadge>
            <BaseBadge tone="neutral">{{ soulTraits.commute_mode }}</BaseBadge>
            <BaseBadge v-for="v in soulTraits.favorite_venues.slice(0, 3)" :key="v" tone="online">
              {{ v }}
            </BaseBadge>
          </div>
          <div v-if="fileTab === 'journal'" class="stack" style="gap: 6px; max-height: 220px; overflow-y: auto">
            <div v-if="journalEntries.length === 0" class="muted" style="font-size: 12px">
              No daily reflections yet — SoulDirector records highlights here as this agent lives in the city.
            </div>
            <div
              v-for="(line, i) in [...journalEntries].reverse()"
              :key="i"
              class="mono"
              style="font-size: 11px; padding: 6px 8px; border-radius: 6px; background: var(--bg-subtle); border: 1px solid var(--border)"
            >
              {{ line.replace(/^- /, '') }}
            </div>
          </div>
          <template v-else>
          <span class="mono muted" style="font-size: 11px; word-break: break-all">
            {{ filesDir || `data/bots/${selectedAgent.id}` }}/{{
              fileTab === 'soul' ? 'soul.md' : fileTab === 'prompt' ? 'prompt.md' : 'skills.md'
            }}
          </span>
          <textarea
            v-if="fileTab === 'soul'"
            v-model="soulMd"
            rows="10"
            class="md-area mono"
          />
          <textarea
            v-else-if="fileTab === 'prompt'"
            v-model="promptMd"
            rows="8"
            class="md-area mono"
          />
          <textarea
            v-else
            v-model="skillsMd"
            rows="8"
            class="md-area mono"
          />
          </template>
          <div class="row">
            <BaseButton variant="primary" size="sm" :loading="saving" @click="saveBotFiles">
              Save Markdown
            </BaseButton>
            <BaseButton size="sm" :loading="saving" @click="saveBotFiles().then(restartBot)">
              Save &amp; Restart
            </BaseButton>
          </div>
        </BaseCard>
      </div>
    </BaseDrawer>
  </div>
</template>

<style scoped>
.hq-split {
  display: flex;
  height: calc(100vh - var(--topbar-height) - 32px);
  width: 100%;
  gap: 0;
  min-height: 0;
}
.hq-split.embed {
  height: 100vh;
  height: 100dvh;
}
.hq-split.dragging {
  user-select: none;
  cursor: col-resize;
}
.pane {
  height: 100%;
  min-width: 0;
  min-height: 0;
}
.village-pane {
  flex: 1 1 0;
}
.residents-hud {
  position: absolute;
  top: 12px;
  left: 12px;
  z-index: 12;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  max-width: calc(100% - 24px);
}
.resident-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: color-mix(in srgb, var(--bg-surface) 88%, transparent);
  backdrop-filter: blur(8px);
  color: var(--text-primary);
  font-size: 12px;
  cursor: pointer;
}
.resident-pill:hover {
  border-color: var(--accent-primary);
}
.resident-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}
.resident-role {
  color: var(--text-secondary);
  font-size: 11px;
}
.splitter {
  width: 12px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: col-resize;
}
.drag-grip {
  width: 3px;
  height: 48px;
  border-radius: var(--radius-sm);
  background: var(--border-subtle);
  transition: background var(--transition-fast), height var(--transition-fast);
}
.splitter:hover .drag-grip,
.hq-split.dragging .drag-grip {
  background: var(--accent-primary);
  height: 72px;
}
.select-input {
  width: 100%;
  padding: var(--space-2);
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-canvas);
  color: var(--text-primary);
  font-size: var(--text-sm);
}
.md-area {
  width: 100%;
  padding: var(--space-2);
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-canvas);
  color: var(--text-primary);
  font-size: 12px;
  line-height: 1.45;
  resize: vertical;
}
@media (max-width: 900px) {
  .hq-split {
    flex-direction: column;
  }
  .chat-pane {
    width: 100% !important;
    height: 55%;
  }
  .splitter {
    display: none;
  }
}
</style>
