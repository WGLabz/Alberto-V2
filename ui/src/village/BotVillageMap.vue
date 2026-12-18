<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { VueFlow, useVueFlow, type Edge, type Node, type NodeDragEvent } from '@vue-flow/core';
import { Background } from '@vue-flow/background';
import { Controls } from '@vue-flow/controls';
import { RotateCcw, Wrench } from 'lucide-vue-next';
import VillageEdge from './VillageEdge.vue';
import VillageNode from './VillageNode.vue';
import { useVillageWs, type ActivePacket, type VillageAgent } from '@/composables/useVillageWs';

import '@vue-flow/core/dist/style.css';
import '@vue-flow/core/dist/theme-default.css';
import '@vue-flow/controls/dist/style.css';

const POS_STORAGE_KEY = 'alberto_village_positions_v1';

const props = defineProps<{
  agents: VillageAgent[];
  pendingAgentIds: Set<string>;
  activePackets?: Record<string, ActivePacket>;
}>();

const emit = defineEmits<{
  (e: 'select', agent: VillageAgent): void;
  (e: 'chat', agent: VillageAgent): void;
}>();

const villageWs = useVillageWs();

function loadSavedPositions(): Record<string, { x: number; y: number }> {
  try {
    return JSON.parse(localStorage.getItem(POS_STORAGE_KEY) || '{}') as Record<
      string,
      { x: number; y: number }
    >;
  } catch {
    return {};
  }
}

const savedPositions = ref<Record<string, { x: number; y: number }>>(loadSavedPositions());

function defaultPosition(
  id: string,
  index: number,
  total: number,
  row: 'master' | 'specialist' | 'minion' = 'specialist',
) {
  if (id === 'master' || row === 'master') return { x: 320, y: 70 };
  const spacing = 248;
  const totalWidth = (Math.max(total, 1) - 1) * spacing;
  const startX = 329 - totalWidth / 2;
  const y = row === 'minion' ? 395 : 235;
  return { x: Math.round(startX + index * spacing), y };
}

const master = computed(
  () =>
    props.agents.find((a) => a.id === 'master') ?? {
      id: 'master',
      name: 'Butler Master',
      role: 'master',
      status: 'online',
    },
);

const specialists = computed(() =>
  props.agents.filter(
    (a) => a.id !== 'master' && a.category !== 'minion' && a.category !== 'scout',
  ),
);
const minions = computed(() =>
  props.agents.filter((a) => a.category === 'minion' || a.category === 'scout'),
);

const nodes = ref<Node[]>([]);
const edges = ref<Edge[]>([]);

function syncGraph() {
  const specs = specialists.value;
  const mins = minions.value;
  const nextNodes: Node[] = [];
  const nextEdges: Edge[] = [];

  const m = master.value;
  nextNodes.push({
    id: m.id,
    type: 'village',
    position: savedPositions.value[m.id] ?? defaultPosition('master', 0, specs.length, 'master'),
    data: {
      agent: m,
      isMaster: true,
      hasHitl: props.pendingAgentIds.has(m.id),
      specialistCount: specs.length,
      onInspect: (a: VillageAgent) => emit('select', a),
      onChat: (a: VillageAgent) => emit('chat', a),
    },
  });

  const packetList = Object.values(props.activePackets ?? {});
  const inFlight = villageWs.inFlightRoutes.value;

  specs.forEach((sp, idx) => {
    const starPackets = packetList.filter(
      (p) => (p.from === m.id && p.to === sp.id) || (p.from === sp.id && p.to === m.id),
    );
    const rk = [m.id, sp.id].sort().join('<->');
    const isActive = starPackets.length > 0 || Boolean(inFlight[rk]);
    const isOnline = sp.status === 'online' || sp.status === 'working';

    nextNodes.push({
      id: sp.id,
      type: 'village',
      position: savedPositions.value[sp.id] ?? defaultPosition(sp.id, idx, specs.length, 'specialist'),
      data: {
        agent: sp,
        isMaster: false,
        hasHitl: props.pendingAgentIds.has(sp.id) || sp.status === 'input_required',
        onInspect: (a: VillageAgent) => emit('select', a),
        onChat: (a: VillageAgent) => emit('chat', a),
      },
    });

    // Strict star-topology edge: Butler <-> Specialist with concurrent live packets
    nextEdges.push({
      id: `star-${m.id}-${sp.id}`,
      source: m.id,
      target: sp.id,
      type: 'village',
      class: 'star-road',
      data: {
        isOnline,
        isActive,
        packets: starPackets,
      },
    });
  });

  // Minions: no permanent static road — render ephemeral glowing edge for each active caller
  mins.forEach((mn, idx) => {
    nextNodes.push({
      id: mn.id,
      type: 'village',
      position: savedPositions.value[mn.id] ?? defaultPosition(mn.id, idx, mins.length, 'minion'),
      data: {
        agent: mn,
        isMaster: false,
        hasHitl: false,
        onInspect: (a: VillageAgent) => emit('select', a),
        onChat: (a: VillageAgent) => emit('select', a),
      },
    });

    const minionPacketsByCaller = new Map<string, ActivePacket[]>();
    for (const pkt of packetList) {
      if (pkt.to === mn.id || pkt.from === mn.id) {
        const callerId = (pkt.to === mn.id ? pkt.from : pkt.to) || m.id;
        const list = minionPacketsByCaller.get(callerId) ?? [];
        list.push(pkt);
        minionPacketsByCaller.set(callerId, list);
      }
    }
    for (const [callerId, pkts] of minionPacketsByCaller.entries()) {
      nextEdges.push({
        id: `minion-live-${callerId}-${mn.id}`,
        source: callerId,
        target: mn.id,
        type: 'village',
        class: 'star-road minion-road',
        data: {
          isOnline: true,
          isActive: true,
          packets: pkts,
        },
      });
    }
  });

  // Incremental in-place updates so VueFlow never tears down active SVG animations on status/packet ticks
  const curNodes = nodes.value as Node[];
  const sameNodeIds =
    curNodes.length === nextNodes.length &&
    nextNodes.every((nextN) => curNodes.some((n) => n.id === nextN.id));
  if (sameNodeIds) {
    for (const nextN of nextNodes) {
      const cur = curNodes.find((n) => n.id === nextN.id);
      if (cur) {
        cur.data = nextN.data;
        if (savedPositions.value[nextN.id]) {
          cur.position = savedPositions.value[nextN.id];
        }
      }
    }
  } else {
    nodes.value = nextNodes;
  }

  const curEdges = edges.value as Edge[];
  const sameEdgeIds =
    curEdges.length === nextEdges.length &&
    nextEdges.every((nextE) => curEdges.some((e) => e.id === nextE.id));
  if (sameEdgeIds) {
    for (const nextE of nextEdges) {
      const cur = curEdges.find((e) => e.id === nextE.id);
      if (cur) cur.data = nextE.data;
    }
  } else {
    edges.value = nextEdges;
  }
}

// Only sync VueFlow graph topology when agent roster or active minion edges change
// (live status & packet ticks flow directly into VillageNode/VillageEdge in <16ms)
const topologyKey = computed(() => {
  const agentKey = props.agents.map((a) => `${a.id}:${a.name}:${a.category ?? ''}:${a.model_name ?? ''}`).join('|');
  const minionIds = new Set(minions.value.map((m) => m.id));
  const minionEdgeKey = Object.values(props.activePackets ?? {})
    .filter((p) => minionIds.has(p.to) || minionIds.has(p.from))
    .map((p) => [p.from, p.to].sort().join('<->'))
    .sort()
    .join(',');
  return `${agentKey}#${minionEdgeKey}`;
});

watch(topologyKey, syncGraph, { immediate: true });

function onNodeDragStop(event: NodeDragEvent) {
  const n = event.node;
  savedPositions.value = {
    ...savedPositions.value,
    [n.id]: { x: Math.round(n.position.x), y: Math.round(n.position.y) },
  };
  localStorage.setItem(POS_STORAGE_KEY, JSON.stringify(savedPositions.value));
}

const { fitView } = useVueFlow();

function onPaneReady() {
  void fitView({ padding: 0.38, maxZoom: 0.88 });
}

function resetLayout() {
  savedPositions.value = {};
  localStorage.removeItem(POS_STORAGE_KEY);
  syncGraph();
  void fitView({ padding: 0.38, maxZoom: 0.88, duration: 250 });
}

const statusCounts = computed(() => {
  let online = 0;
  let working = 0;
  let sleeping = 0;
  let offline = 0;
  for (const a of props.agents) {
    if (a.status === 'online') online++;
    else if (a.status === 'working') working++;
    else if (a.status === 'sleeping') sleeping++;
    else offline++;
  }
  return { online, working, sleeping, offline, hitl: props.pendingAgentIds.size };
});
</script>

<template>
  <div class="village-flow-wrap">
    <VueFlow
      v-model:nodes="nodes"
      v-model:edges="edges"
      :min-zoom="0.3"
      :max-zoom="1.2"
      :nodes-connectable="false"
      @pane-ready="onPaneReady"
      @node-drag-stop="onNodeDragStop"
    >
      <template #node-village="nodeProps">
        <VillageNode :data="nodeProps.data" />
      </template>

      <template #edge-village="edgeProps">
        <VillageEdge v-bind="edgeProps" />
      </template>

      <Background pattern-color="var(--border-subtle)" :gap="24" :size="1.2" />
      <Controls position="bottom-left" />
    </VueFlow>

    <!-- Floating top-left retro arcade HQ HUD badge -->
    <div class="hud-badge mono" aria-hidden="true">
      <span class="hud-radar" />
      <span>ALBERTO HQ · STAR MESH</span>
    </div>

    <!-- Ambient drifting pixel fireflies -->
    <div class="fireflies" aria-hidden="true">
      <span class="ff f1" />
      <span class="ff f2" />
      <span class="ff f3" />
      <span class="ff f4" />
      <span class="ff f5" />
    </div>

    <!-- Floating top-right telemetry + Reset Layout -->
    <div class="legend-bar" aria-label="Village telemetry summary">
      <span class="leg-item"><i class="leg-dot online" /> {{ statusCounts.online }} online</span>
      <span v-if="statusCounts.working" class="leg-item"><i class="leg-dot working" /> {{ statusCounts.working }} working</span>
      <span v-if="statusCounts.hitl" class="leg-item"><i class="leg-dot hitl" /> {{ statusCounts.hitl }} HITL</span>
      <span v-if="statusCounts.sleeping" class="leg-item"><i class="leg-dot offline" /> {{ statusCounts.sleeping }} sleeping</span>
      <span v-if="statusCounts.offline" class="leg-item"><i class="leg-dot offline" /> {{ statusCounts.offline }} offline</span>
      <button type="button" class="reset-btn" title="Reset node positions" @click="resetLayout">
        <RotateCcw :size="12" />
        <span>Reset</span>
      </button>
    </div>

    <!-- Bottom-right Tool Shed HUD (sparks on helper.invoked) -->
    <RouterLink
      to="/helpers"
      class="tool-shed-hud mono"
      :class="{ sparking: Boolean(villageWs.lastHelperSpark.value) }"
      title="Open Tool Shed (Sandboxed JS Helpers)"
    >
      <Wrench :size="13" />
      <span v-if="villageWs.lastHelperSpark.value">
        Tool Shed · {{ villageWs.lastHelperSpark.value.helperId }} ({{ villageWs.lastHelperSpark.value.durationMs }}ms)
      </span>
      <span v-else>Tool Shed</span>
    </RouterLink>
  </div>
</template>

<style scoped>
.village-flow-wrap {
  position: relative;
  width: 100%;
  height: 100%;
  min-height: 460px;
  background:
    radial-gradient(circle at 50% 22%, rgba(79, 140, 255, 0.16), transparent 48%),
    radial-gradient(circle at 22% 78%, rgba(56, 189, 248, 0.08), transparent 42%),
    radial-gradient(circle at 78% 78%, rgba(46, 160, 67, 0.08), transparent 42%),
    var(--bg-canvas);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  overflow: hidden;
}
.village-flow-wrap :deep(.vue-flow__edge-path) {
  filter: drop-shadow(0 0 6px rgba(79, 140, 255, 0.45));
}
.hud-badge {
  position: absolute;
  top: var(--space-3);
  left: var(--space-3);
  z-index: 10;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 6px 12px;
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  box-shadow: var(--shadow-sm);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.06em;
  color: var(--text-primary);
}
.hud-radar {
  width: 8px;
  height: 8px;
  border-radius: var(--radius-full);
  background: var(--status-online);
  box-shadow: 0 0 10px var(--status-online);
  animation: radar-blink 1.8s ease-in-out infinite;
}
@keyframes radar-blink {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.35; transform: scale(0.8); }
}
.fireflies {
  position: absolute;
  inset: 0;
  pointer-events: none;
  z-index: 1;
}
.ff {
  position: absolute;
  width: 4px;
  height: 4px;
  border-radius: var(--radius-full);
  background: var(--status-working);
  opacity: 0.35;
  box-shadow: 0 0 8px var(--status-working);
  animation: drift 9s ease-in-out infinite;
}
.f1 { top: 18%; left: 14%; animation-delay: 0s; }
.f2 { top: 72%; left: 22%; animation-delay: 2s; background: var(--status-online); }
.f3 { top: 28%; left: 82%; animation-delay: 3.5s; background: var(--accent-primary); }
.f4 { top: 68%; left: 76%; animation-delay: 1.2s; }
.f5 { top: 48%; left: 48%; animation-delay: 4.5s; background: var(--status-approval); }
@keyframes drift {
  0%, 100% { transform: translate(0, 0); opacity: 0.18; }
  50% { transform: translate(14px, -18px); opacity: 0.65; }
}
.legend-bar {
  position: absolute;
  top: var(--space-3);
  right: var(--space-3);
  z-index: 10;
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: 6px var(--space-3);
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  box-shadow: var(--shadow-sm);
  font-size: var(--text-xs);
  color: var(--text-secondary);
}
.leg-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.leg-dot {
  width: 7px;
  height: 7px;
  border-radius: var(--radius-full);
  display: inline-block;
}
.leg-dot.online { background: var(--status-online); }
.leg-dot.working { background: var(--status-working); }
.leg-dot.hitl { background: var(--status-approval); }
.leg-dot.offline { background: var(--status-offline); }
.reset-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 8px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-primary);
  font-size: 11px;
  cursor: pointer;
}
.reset-btn:hover {
  border-color: var(--accent-primary);
}
.village-flow-wrap :deep(.vue-flow__controls) {
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  overflow: hidden;
}
.village-flow-wrap :deep(.vue-flow__controls-button) {
  background: var(--bg-surface);
  border-bottom: 1px solid var(--border-subtle);
  fill: var(--text-primary);
}
.village-flow-wrap :deep(.vue-flow__controls-button:hover) {
  background: var(--bg-elevated);
}
.tool-shed-hud {
  position: absolute;
  bottom: var(--space-3);
  right: var(--space-3);
  z-index: 10;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-secondary);
  font-size: 11px;
  text-decoration: none;
  box-shadow: var(--shadow-sm);
  transition: border-color var(--transition-fast), box-shadow var(--transition-fast), color var(--transition-fast);
}
.tool-shed-hud:hover {
  border-color: var(--accent-primary);
  color: var(--text-primary);
}
.tool-shed-hud.sparking {
  border-color: var(--status-working);
  color: var(--text-primary);
  box-shadow: 0 0 14px rgba(56, 189, 248, 0.55);
}
</style>
