<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue';
import { useRoute } from 'vue-router';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseCard from '@/components/base/BaseCard.vue';
import BaseDrawer from '@/components/base/BaseDrawer.vue';
import Village3DMap from '@/village3d/Village3DMap.vue';
import type { HelperSummary, MemoryLibraryStats, PostOfficeStats } from '@/village3d/types';
import ChatView from '@/views/ChatView.vue';
import { useApi } from '@/composables/useApi';
import { useAuthStore, type UserInfo } from '@/stores/auth';
import { useUiStore } from '@/stores/ui';
import { embedHiddenParts } from '@/embed/useEmbedOptions';
import { useVillageWs, type VillageAgent } from '@/composables/useVillageWs';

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
const mcpToolCount = ref<number>(0);
const pendingAgentIds = ref<Set<string>>(new Set());
const activeChatAgentId = ref<string>(String(route.query.agent ?? 'master'));
const loading = ref(true);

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
    const [agentRes, boot, helperRes, mcpRes] = await Promise.all([
      request<{ items: VillageAgent[] }>('/api/v1/agents'),
      request<{ pending_approvals: Array<{ agent_id: string }>; residents?: UserInfo[] }>(
        '/api/v1/bootstrap',
      ),
      request<{ items: HelperSummary[] }>('/api/v1/helpers').catch(() => ({ items: [] })),
      request<{ items: unknown[] }>('/api/v1/tools/mcp').catch(() => ({ items: [] })),
    ]);
    agents.value = agentRes.items;
    residents.value =
      boot.residents && boot.residents.length > 0
        ? boot.residents
        : auth.currentUser
          ? [auth.currentUser]
          : [];
    helpers.value = helperRes.items ?? [];
    mcpToolCount.value = mcpRes.items?.length ?? 0;
    pendingAgentIds.value = new Set(boot.pending_approvals.map((a) => a.agent_id));
    void loadMemoryStats();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    loading.value = false;
  }
}

async function openResidentDrawer(person: UserInfo) {
  villageMapRef.value?.focusFamilyCity();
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
      <div v-if="loading" class="skeleton" style="width: 100%; height: 100%" />
      <Village3DMap
        v-else
        ref="villageMapRef"
        :agents="liveAgents"
        :helpers="helpers"
        :mcp-tool-count="mcpToolCount"
        :residents="residents"
        :chatting-user-id="chattingUserId"
        :memory-stats="memoryStats"
        :post-office-stats="postOfficeStats"
        :pending-agent-ids="livePendingAgentIds"
        :active-packets="ws.activePackets.value"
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
