<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue';
import { useRoute } from 'vue-router';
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
const villageMapRef = ref<{ focusFamilyCity: () => void } | null>(null);
const helpers = ref<HelperSummary[]>([]);
const mcpToolCount = ref<number>(0);
const maintenanceStatus = ref<'clean' | 'drifted' | 'error' | 'pending' | 'off'>('clean');
const unreadAttentionCount = ref<number>(0);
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

function onPointerMove(ev: PointerEvent) {
  if (!draggingSplit.value || !splitContainerEl.value) return;
  const rect = splitContainerEl.value.getBoundingClientRect();
  if (rect.width <= 0) return;
  const pct = ((ev.clientX - rect.left) / rect.width) * 100;
  chatWidthPct.value = Math.round(Math.min(72, Math.max(26, pct)));
}

function onPointerUp() {
  if (!draggingSplit.value) return;
  draggingSplit.value = false;
  localStorage.setItem(SPLIT_STORAGE_KEY, String(chatWidthPct.value));
}

function postMobileBridge(payload: Record<string, unknown>) {
  const bridge = (window as { AlbertoBridge?: { postMessage(msg: string): void } }).AlbertoBridge;
  if (bridge && typeof bridge.postMessage === 'function') {
    bridge.postMessage(JSON.stringify(payload));
  }
}

function onSelectAgent(agent: VillageAgent) {
  postMobileBridge({
    type: 'select_agent',
    agent_id: agent.id,
    name: agent.name,
    category: agent.category ?? 'bot',
  });
}

function focusChatWith(agent: VillageAgent) {
  activeChatAgentId.value = agent.id;
  postMobileBridge({
    type: 'chat_agent',
    agent_id: agent.id,
    name: agent.name,
    category: agent.category ?? 'bot',
  });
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

let memStatsTimer: ReturnType<typeof setTimeout> | null = null;
function scheduleLoadMemoryStats() {
  if (memStatsTimer) return;
  memStatsTimer = setTimeout(() => {
    memStatsTimer = null;
    void loadMemoryStats();
  }, 800);
}

watch(
  () => ws.lastGraphPulseTs.value,
  () => {
    scheduleLoadMemoryStats();
  },
);

watch(
  () => ws.lastDriftTs.value,
  () => {
    void request<{ items: unknown[] }>('/api/v1/tools/mcp')
      .then((r) => {
        mcpToolCount.value = r.items?.length ?? 0;
      })
      .catch(() => undefined);
    void request<{
      maintenance?: { mcp_drift?: { interval_sec?: number; last_run_at?: string | null; last_drifted?: number; last_errors?: unknown[] } };
    }>('/api/v1/bootstrap')
      .then((b) => {
        const md = b.maintenance?.mcp_drift;
        if (!md || (md.interval_sec ?? 0) <= 0) maintenanceStatus.value = 'off';
        else if ((md.last_errors?.length ?? 0) > 0) maintenanceStatus.value = 'error';
        else if ((md.last_drifted ?? 0) > 0) maintenanceStatus.value = 'drifted';
        else if (md.last_run_at) maintenanceStatus.value = 'clean';
        else maintenanceStatus.value = 'pending';
      })
      .catch(() => undefined);
  },
);

watch(
  () => ws.lastHelperTs.value,
  () => {
    void request<{ items: HelperSummary[] }>('/api/v1/helpers')
      .then((r) => {
        helpers.value = r.items ?? [];
      })
      .catch(() => undefined);
  },
);

watch(
  () => ws.lastSoulRefreshTs.value,
  () => {
    void request<{ items: VillageAgent[] }>('/api/v1/agents')
      .then((r) => {
        agents.value = r.items;
      })
      .catch(() => undefined);
  },
);

watch(
  () => ws.unreadAttentionCount.value,
  (val) => {
    unreadAttentionCount.value = val;
  },
);

async function loadBootstrap() {
  loading.value = true;
  try {
    const [agentRes, boot, helperRes, mcpRes] = await Promise.all([
      request<{ items: VillageAgent[] }>('/api/v1/agents'),
      request<{
        pending_approvals: Array<{ agent_id: string }>;
        residents?: UserInfo[];
        unread_attention_count?: number;
        post_office_stats?: PostOfficeStats;
        maintenance?: {
          mcp_drift?: {
            interval_sec?: number;
            last_run_at?: string | null;
            last_drifted?: number;
            last_errors?: unknown[];
          };
        };
      }>('/api/v1/bootstrap'),
      request<{ items: HelperSummary[] }>('/api/v1/helpers').catch(() => ({ items: [] })),
      request<{ items: unknown[] }>('/api/v1/tools/mcp').catch(() => ({ items: [] })),
    ]);
    agents.value = agentRes.items;
    if (typeof boot.unread_attention_count === 'number') {
      unreadAttentionCount.value = boot.unread_attention_count;
      ws.unreadAttentionCount.value = boot.unread_attention_count;
    }
    if (boot.post_office_stats) {
      postOfficeStats.value = boot.post_office_stats;
    }
    if (boot.maintenance?.mcp_drift) {
      const md = boot.maintenance.mcp_drift;
      if ((md.interval_sec ?? 0) <= 0) maintenanceStatus.value = 'off';
      else if ((md.last_errors?.length ?? 0) > 0) maintenanceStatus.value = 'error';
      else if ((md.last_drifted ?? 0) > 0) maintenanceStatus.value = 'drifted';
      else if (md.last_run_at) maintenanceStatus.value = 'clean';
      else maintenanceStatus.value = 'pending';
    }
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
  const pkts = Object.values(ws.activePackets.value);
  const isBackground = pkts.some(
    (pkt) =>
      pkt.from === 'telegram-post' ||
      pkt.to === 'telegram-post' ||
      pkt.from.startsWith('scout_') ||
      pkt.to.startsWith('scout_'),
  );
  if (isBackground) return null;
  const hasDirectOrMasterTraffic =
    pkts.length === 0 ||
    pkts.some((pkt) => pkt.to === activeAgent.id || pkt.from === 'master' || pkt.to === 'master');
  return hasDirectOrMasterTraffic ? (auth.currentUser?.id ?? null) : null;
});

onMounted(() => {
  void loadBootstrap();
  window.addEventListener('pointermove', onPointerMove);
  window.addEventListener('pointerup', onPointerUp);
  window.addEventListener('pointercancel', onPointerUp);
});

onUnmounted(() => {
  if (memStatsTimer) {
    clearTimeout(memStatsTimer);
    memStatsTimer = null;
  }
  window.removeEventListener('pointermove', onPointerMove);
  window.removeEventListener('pointerup', onPointerUp);
  window.removeEventListener('pointercancel', onPointerUp);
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
      @pointerdown.prevent="startDragSplit"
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
        :unread-attention-count="unreadAttentionCount"
        :maintenance-status="maintenanceStatus"
        :pending-agent-ids="livePendingAgentIds"
        :active-packets="ws.activePackets.value"
        @select="onSelectAgent"
        @chat="focusChatWith"
      />
    </div>
  </div>
</template>

<style scoped>
.hq-split {
  display: flex;
  flex: 1;
  height: 100%;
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
  touch-action: none;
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
@media (max-width: 900px) {
  .hq-split {
    flex-direction: column;
  }
  .chat-pane {
    width: 100% !important;
    height: 48%;
  }
  .village-pane {
    min-height: 300px;
  }
  .splitter {
    display: none;
  }
}
</style>
