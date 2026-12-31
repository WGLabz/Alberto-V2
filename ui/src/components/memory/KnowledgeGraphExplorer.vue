<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue';
import { VueFlow, useVueFlow, type Edge, type Node, type NodeMouseEvent } from '@vue-flow/core';
import { Background } from '@vue-flow/background';
import { Controls } from '@vue-flow/controls';
import { RefreshCw, RotateCcw, Search } from 'lucide-vue-next';
import BaseButton from '@/components/base/BaseButton.vue';
import KnowledgeGraphNode from './KnowledgeGraphNode.vue';
import { entityTypeColor } from './entityTypeColors';
import { useApi } from '@/composables/useApi';
import { useUiStore } from '@/stores/ui';

import '@vue-flow/core/dist/style.css';
import '@vue-flow/core/dist/theme-default.css';
import '@vue-flow/controls/dist/style.css';

export interface GraphNodeItem {
  id: string;
  label: string;
  entity_type: string;
  summary: string;
  properties?: Record<string, unknown>;
  locked_fields?: string[];
  fact_count: number;
  active_fact_count: number;
}

export interface GraphEdgeItem {
  id: string;
  source: string;
  target: string;
  predicate: string;
  fact_count: number;
  active: boolean;
}

export interface GraphFactItem {
  id: string;
  predicate: string;
  subject_id: string;
  object_id: string;
  statement: string;
  status: string;
  source_tier: number;
  confidence: number;
  valid_from?: string | null;
  valid_to?: string | null;
  recorded_at: string;
  superseded_at?: string | null;
  active_at_as_of: boolean;
  user_locked?: boolean;
}

export interface GraphSnapshotResponse {
  as_of: string | null;
  entity_id: string | null;
  nodes: GraphNodeItem[];
  edges: GraphEdgeItem[];
  facts: GraphFactItem[];
  timeline_points: string[];
}

const props = withDefaults(
  defineProps<{
    selectedEntityId?: string | null;
    focusedEntityId?: string | null;
    initialTypeFilter?: string;
    refreshTick?: number;
  }>(),
  {
    selectedEntityId: null,
    focusedEntityId: null,
    initialTypeFilter: 'ALL',
    refreshTick: 0,
  },
);

const emit = defineEmits<{
  (e: 'select-entity', entity: GraphNodeItem | null): void;
  (e: 'clear-focus'): void;
  (e: 'snapshot-loaded', snapshot: GraphSnapshotResponse): void;
}>();

const { request } = useApi();
const ui = useUiStore();
const { fitView } = useVueFlow();

const loading = ref(false);
const rawNodes = ref<GraphNodeItem[]>([]);
const rawEdges = ref<GraphEdgeItem[]>([]);
const facts = ref<GraphFactItem[]>([]);

const typeFilter = ref<string>(props.initialTypeFilter || 'ALL');
const filterQuery = ref<string>('');

watch(
  () => props.initialTypeFilter,
  (val) => {
    if (val) typeFilter.value = val;
  },
);

const entityTypeCounts = computed(() => {
  const counts = new Map<string, number>();
  for (const n of rawNodes.value) {
    const t = n.entity_type || 'Entity';
    counts.set(t, (counts.get(t) ?? 0) + 1);
  }
  return Array.from(counts.entries())
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([type, count]) => ({ type, count, color: entityTypeColor(type) }));
});

const filteredNodes = computed(() => {
  const q = filterQuery.value.trim().toLowerCase();
  return rawNodes.value.filter((n) => {
    if (typeFilter.value !== 'ALL' && n.entity_type !== typeFilter.value) return false;
    if (q && !n.label.toLowerCase().includes(q) && !n.entity_type.toLowerCase().includes(q)) return false;
    return true;
  });
});

const filteredNodeIds = computed(() => new Set(filteredNodes.value.map((n) => n.id)));

const activeHighlightId = computed(() => props.selectedEntityId ?? null);

const highlightedNeighbors = computed(() => {
  const focus = activeHighlightId.value;
  if (!focus) return new Set<string>();
  const set = new Set<string>([focus]);
  for (const e of rawEdges.value) {
    if (e.source === focus) set.add(e.target);
    if (e.target === focus) set.add(e.source);
  }
  return set;
});

/** Deterministic force-directed spring layout grouping connected hubs into clean constellations. */
function computeForcePositions(
  nodes: GraphNodeItem[],
  edges: GraphEdgeItem[],
): Map<string, { x: number; y: number }> {
  const pos = new Map<string, { x: number; y: number }>();
  if (nodes.length === 0) return pos;

  // Seed by entity_type sector so same-type islands start separated
  const types = Array.from(new Set(nodes.map((n) => n.entity_type || 'Entity'))).sort();
  const typeIndex = new Map(types.map((t, i) => [t, i]));
  const sectorCount = Math.max(1, types.length);
  const perTypeIdx = new Map<string, number>();

  for (const n of nodes) {
    const t = n.entity_type || 'Entity';
    const sIdx = typeIndex.get(t) ?? 0;
    const localIdx = perTypeIdx.get(t) ?? 0;
    perTypeIdx.set(t, localIdx + 1);
    const sectorAngle = (2 * Math.PI * sIdx) / sectorCount;
    const ringR = 260 + Math.floor(localIdx / 6) * 140;
    const jitterAngle = sectorAngle + ((localIdx % 6) - 2.5) * 0.22;
    pos.set(n.id, {
      x: Math.cos(jitterAngle) * ringR,
      y: Math.sin(jitterAngle) * ringR,
    });
  }

  const idSet = new Set(nodes.map((n) => n.id));
  const validEdges = edges.filter((e) => idSet.has(e.source) && idSet.has(e.target));
  const vx = new Map<string, number>(nodes.map((n) => [n.id, 0]));
  const vy = new Map<string, number>(nodes.map((n) => [n.id, 0]));

  const iterations = Math.min(40, Math.max(25, 65 - Math.floor(nodes.length / 2)));
  const repulseK = 36000;
  const springLen = 210;
  const springK = 0.045;
  const gravityK = 0.012;

  for (let iter = 0; iter < iterations; iter += 1) {
    // Pairwise repulsion (prevents pill overlap)
    for (let i = 0; i < nodes.length; i += 1) {
      const a = nodes[i];
      const pa = pos.get(a.id)!;
      for (let j = i + 1; j < nodes.length; j += 1) {
        const b = nodes[j];
        const pb = pos.get(b.id)!;
        let dx = pa.x - pb.x;
        let dy = pa.y - pb.y;
        const distSq = dx * dx + dy * dy + 1;
        const dist = Math.sqrt(distSq);
        // Stronger horizontal separation since pills are wider than tall
        const force = repulseK / distSq;
        dx = (dx / dist) * force * 1.35;
        dy = (dy / dist) * force * 0.9;
        vx.set(a.id, vx.get(a.id)! + dx);
        vy.set(a.id, vy.get(a.id)! + dy);
        vx.set(b.id, vx.get(b.id)! - dx);
        vy.set(b.id, vy.get(b.id)! - dy);
      }
    }

    // Edge springs (pulls connected entities into clean constellations)
    for (const e of validEdges) {
      const pa = pos.get(e.source)!;
      const pb = pos.get(e.target)!;
      const dx = pb.x - pa.x;
      const dy = pb.y - pa.y;
      const dist = Math.sqrt(dx * dx + dy * dy) || 1;
      const pull = (dist - springLen) * springK;
      const fx = (dx / dist) * pull;
      const fy = (dy / dist) * pull;
      vx.set(e.source, vx.get(e.source)! + fx);
      vy.set(e.source, vy.get(e.source)! + fy);
      vx.set(e.target, vx.get(e.target)! - fx);
      vy.set(e.target, vy.get(e.target)! - fy);
    }

    // Gentle gravity + damped step
    const damping = 0.72;
    for (const n of nodes) {
      const p = pos.get(n.id)!;
      const nx = (vx.get(n.id)! - p.x * gravityK) * damping;
      const ny = (vy.get(n.id)! - p.y * gravityK) * damping;
      const cap = 42;
      p.x += Math.max(-cap, Math.min(cap, nx));
      p.y += Math.max(-cap, Math.min(cap, ny));
      vx.set(n.id, 0);
      vy.set(n.id, 0);
    }
  }

  // Final overlap-clearance pass so no two pills ever touch
  for (let pass = 0; pass < 3; pass += 1) {
    for (let i = 0; i < nodes.length; i += 1) {
      const pa = pos.get(nodes[i].id)!;
      for (let j = i + 1; j < nodes.length; j += 1) {
        const pb = pos.get(nodes[j].id)!;
        const dx = pb.x - pa.x;
        const dy = pb.y - pa.y;
        const minX = 215;
        const minY = 64;
        if (Math.abs(dx) < minX && Math.abs(dy) < minY) {
          const pushX = ((dx >= 0 ? 1 : -1) * (minX - Math.abs(dx))) / 2;
          const pushY = ((dy >= 0 ? 1 : -1) * (minY - Math.abs(dy))) / 2;
          if (Math.abs(pushX) < Math.abs(pushY)) {
            pa.x -= pushX;
            pb.x += pushX;
          } else {
            pa.y -= pushY;
            pb.y += pushY;
          }
        }
      }
    }
  }

  return pos;
}

const layoutPositions = computed(() => {
  const list = filteredNodes.value;
  if (props.focusedEntityId) {
    const pos = new Map<string, { x: number; y: number }>();
    const others = list.filter((n) => n.id !== props.focusedEntityId);
    const radius = Math.max(240, Math.min(460, others.length * 44));
    pos.set(props.focusedEntityId, { x: 0, y: 0 });
    others.forEach((n, idx) => {
      const angle = (2 * Math.PI * idx) / Math.max(1, others.length) - Math.PI / 2;
      pos.set(n.id, {
        x: Math.round(Math.cos(angle) * radius),
        y: Math.round(Math.sin(angle) * radius),
      });
    });
    return pos;
  }
  return computeForcePositions(list, rawEdges.value);
});

const flowNodes = computed<Node[]>(() => {
  const focus = activeHighlightId.value;
  const neighbors = highlightedNeighbors.value;
  return filteredNodes.value.map((item) => {
    const p = layoutPositions.value.get(item.id) ?? { x: 0, y: 0 };
    const isConnected = !focus || neighbors.has(item.id);
    return {
      id: item.id,
      type: 'kg',
      position: { x: Math.round(p.x), y: Math.round(p.y) },
      data: {
        ...item,
        selected: item.id === props.selectedEntityId,
        focused: item.id === props.focusedEntityId,
        highlighted: Boolean(focus && neighbors.has(item.id) && item.id !== focus),
        dimmed: Boolean(focus && !isConnected),
      },
    };
  });
});

const flowEdges = computed<Edge[]>(() => {
  const focus = activeHighlightId.value;
  return rawEdges.value
    .filter((e) => e.active && filteredNodeIds.value.has(e.source) && filteredNodeIds.value.has(e.target))
    .map((e) => {
      const isHi = Boolean(focus && (e.source === focus || e.target === focus));
      const showLabel = isHi || Boolean(props.focusedEntityId);
      return {
        id: e.id,
        source: e.source,
        target: e.target,
        type: 'straight',
        label: showLabel ? e.predicate : undefined,
        animated: isHi,
        class: isHi
          ? 'kg-edge-highlight'
          : focus
            ? 'kg-edge-dim'
            : e.active
              ? 'kg-edge-active'
              : 'kg-edge-inactive',
      };
    });
});

async function loadGraph() {
  loading.value = true;
  try {
    const params = new URLSearchParams();
    params.set('include_historical', 'true');
    if (props.focusedEntityId) params.set('entity_id', props.focusedEntityId);

    const res = await request<GraphSnapshotResponse>(`/api/v1/memory/graph?${params.toString()}`);
    rawNodes.value = res.nodes;
    rawEdges.value = res.edges;
    facts.value = res.facts;
    emit('snapshot-loaded', res);
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    loading.value = false;
  }
}

function onNodeClick(ev: NodeMouseEvent) {
  const found = rawNodes.value.find((n) => n.id === ev.node.id) ?? null;
  emit('select-entity', found);
}

watch(
  () => [typeFilter.value, props.focusedEntityId, rawNodes.value.length],
  async () => {
    await nextTick();
    void fitView({ padding: 0.16, duration: 0 });
  },
);

watch(
  () => [props.focusedEntityId, props.refreshTick],
  () => void loadGraph(),
);

onMounted(() => void loadGraph());
</script>

<template>
  <div class="kg-shell">
    <!-- Compact Top Filter Bar -->
    <div class="kg-toolbar">
      <div class="kg-search-box">
        <Search :size="13" class="muted" />
        <input
          v-model="filterQuery"
          type="text"
          class="kg-search-input"
          placeholder="Filter entities..."
          aria-label="Filter graph entities"
        />
      </div>

      <select
        v-model="typeFilter"
        class="kg-type-select"
        aria-label="Filter by entity type"
      >
        <option value="ALL">All types ({{ rawNodes.length }})</option>
        <option v-for="tc in entityTypeCounts" :key="tc.type" :value="tc.type">
          {{ tc.type }} ({{ tc.count }})
        </option>
      </select>

      <div style="flex: 1" />

      <div class="row">
        <BaseButton
          v-if="focusedEntityId"
          size="sm"
          variant="secondary"
          data-testid="clear-focus-btn"
          @click="emit('clear-focus')"
        >
          <RotateCcw :size="13" />
          All
        </BaseButton>
        <BaseButton size="sm" variant="ghost" :disabled="loading" @click="loadGraph">
          <RefreshCw :size="13" />
        </BaseButton>
      </div>
    </div>

    <!-- Full-Bleed 2D Graph Canvas -->
    <div class="kg-canvas">
      <div v-if="filteredNodes.length === 0 && !loading" class="kg-empty muted">
        <p>No memory entities match this filter or timestamp.</p>
      </div>
      <VueFlow
        v-else
        :nodes="flowNodes"
        :edges="flowEdges"
        :min-zoom="0.12"
        :max-zoom="1.6"
        :nodes-connectable="false"
        :only-render-visible-elements="true"
        fit-view-on-init
        @node-click="onNodeClick"
      >
        <template #node-kg="nodeProps">
          <KnowledgeGraphNode :data="nodeProps.data" />
        </template>
        <Background pattern-color="var(--border-subtle)" :gap="22" :size="1" />
        <Controls position="top-left" />
      </VueFlow>

      <div class="kg-stats mono">
        {{ filteredNodes.length }} entities · {{ flowEdges.length }} links · {{ facts.length }} facts
      </div>
    </div>
  </div>
</template>

<style scoped>
.kg-shell {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 480px;
  gap: var(--space-2);
}
.kg-toolbar {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: nowrap;
  padding: 6px 8px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
}
.kg-search-box {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 8px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  background: var(--bg-canvas);
  min-width: 145px;
  flex-shrink: 0;
  transition: border-color var(--transition-fast);
}
.kg-search-box:focus-within {
  border-color: var(--accent-primary);
}
.kg-search-input {
  border: none;
  outline: none;
  background: transparent;
  color: var(--text-primary);
  font-size: var(--text-xs);
  width: 100%;
}
.kg-type-select {
  padding: 4px 8px;
  font-size: 11px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-canvas);
  color: var(--text-primary);
  flex-shrink: 0;
}
.kg-type-strip {
  display: flex;
  align-items: center;
  gap: 5px;
  flex: 1;
  min-width: 0;
  overflow-x: auto;
  flex-wrap: nowrap;
  scrollbar-width: none;
}
.kg-type-strip::-webkit-scrollbar {
  display: none;
}
.type-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 8px;
  font-size: 11px;
  border-radius: 999px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-canvas);
  color: var(--text-secondary);
  cursor: pointer;
  white-space: nowrap;
  flex-shrink: 0;
}
.type-pill.active {
  border-color: var(--accent-primary);
  color: var(--text-primary);
  background: var(--bg-elevated);
}
.type-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex-shrink: 0;
}
.kg-canvas {
  position: relative;
  flex: 1;
  min-height: 420px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  background:
    radial-gradient(circle at 50% 45%, color-mix(in srgb, var(--accent-primary) 7%, transparent), transparent 55%),
    var(--bg-canvas);
  overflow: hidden;
}
.kg-empty {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 100%;
  min-height: 420px;
  padding: var(--space-4);
}
.kg-stats {
  position: absolute;
  top: var(--space-2);
  right: var(--space-2);
  z-index: 5;
  padding: 4px 8px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-secondary);
  font-size: 11px;
  pointer-events: none;
}
.kg-scrubber {
  position: absolute;
  left: var(--space-3);
  right: var(--space-3);
  bottom: var(--space-3);
  z-index: 6;
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: 6px var(--space-3);
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  box-shadow: var(--shadow-md);
}
.bound {
  font-size: 11px;
  white-space: nowrap;
}
.timeline-slider {
  flex: 1;
  accent-color: var(--accent-primary);
  cursor: pointer;
}
.kg-canvas :deep(.kg-edge-active path) {
  stroke: var(--text-muted);
  stroke-width: 1.1;
  opacity: 0.28;
}
.kg-canvas :deep(.kg-edge-inactive path) {
  stroke: var(--border-subtle);
  stroke-dasharray: 4 4;
  opacity: 0.18;
}
.kg-canvas :deep(.kg-edge-dim path) {
  stroke: var(--border-subtle);
  opacity: 0.08;
}
.kg-canvas :deep(.kg-edge-highlight path) {
  stroke: var(--accent-primary);
  stroke-width: 2;
  opacity: 0.95;
}
.kg-canvas :deep(.vue-flow__edge-text) {
  fill: var(--text-secondary);
  font-size: 10px;
}
.kg-canvas :deep(.vue-flow__edge-textbg) {
  fill: var(--bg-surface);
}
</style>
