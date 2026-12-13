<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import { VueFlow, type Edge, type Node, type NodeMouseEvent } from '@vue-flow/core';
import { Background } from '@vue-flow/background';
import { Controls } from '@vue-flow/controls';
import { Clock, RefreshCw, RotateCcw, Search } from 'lucide-vue-next';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import KnowledgeGraphNode from './KnowledgeGraphNode.vue';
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
    refreshTick?: number;
  }>(),
  {
    selectedEntityId: null,
    focusedEntityId: null,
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

const loading = ref(false);
const rawNodes = ref<GraphNodeItem[]>([]);
const rawEdges = ref<GraphEdgeItem[]>([]);
const facts = ref<GraphFactItem[]>([]);
const timelinePoints = ref<string[]>([]);

const sliderIndex = ref<number>(0);
const isLive = ref<boolean>(true);
const includeHistorical = ref<boolean>(true);
const typeFilter = ref<string>('ALL');
const filterQuery = ref<string>('');

const activeAsOf = computed<string | null>(() => {
  if (isLive.value || timelinePoints.value.length === 0) return null;
  const idx = Math.min(Math.max(0, sliderIndex.value), timelinePoints.value.length - 1);
  return timelinePoints.value[idx] ?? null;
});

const displayTimestamp = computed(() => {
  if (!activeAsOf.value) return 'Live (Now)';
  return activeAsOf.value.replace('T', ' ').slice(0, 19) + 'Z';
});

const entityTypes = computed(() => {
  const set = new Set<string>();
  for (const n of rawNodes.value) set.add(n.entity_type || 'Concept');
  return ['ALL', ...Array.from(set).sort()];
});

const filteredNodes = computed(() => {
  const q = filterQuery.value.trim().toLowerCase();
  return rawNodes.value.filter((n) => {
    if (typeFilter.value !== 'ALL' && n.entity_type !== typeFilter.value) return false;
    if (q && !n.label.toLowerCase().includes(q) && !n.id.toLowerCase().includes(q)) return false;
    return true;
  });
});

const filteredNodeIds = computed(() => new Set(filteredNodes.value.map((n) => n.id)));

const flowNodes = computed<Node[]>(() => {
  const list = filteredNodes.value;
  if (list.length === 0) return [];
  const centerX = 340;
  const centerY = 230;
  const radius = Math.max(250, Math.min(420, list.length * 46));

  return list.map((item, idx) => {
    let x = centerX;
    let y = centerY;
    if (props.focusedEntityId && item.id === props.focusedEntityId) {
      x = centerX;
      y = centerY;
    } else if (list.length > 1) {
      const angle = (2 * Math.PI * idx) / list.length - Math.PI / 2;
      x = Math.round(centerX + radius * Math.cos(angle));
      y = Math.round(centerY + radius * Math.sin(angle));
    }
    return {
      id: item.id,
      type: 'kg',
      position: { x, y },
      data: {
        ...item,
        selected: item.id === props.selectedEntityId,
        focused: item.id === props.focusedEntityId,
      },
    };
  });
});

const flowEdges = computed<Edge[]>(() =>
  rawEdges.value
    .filter((e) => filteredNodeIds.value.has(e.source) && filteredNodeIds.value.has(e.target))
    .map((e) => ({
      id: e.id,
      source: e.source,
      target: e.target,
      label: e.predicate,
      animated: e.active,
      class: e.active ? 'kg-edge-active' : 'kg-edge-inactive',
    })),
);

async function loadGraph() {
  loading.value = true;
  try {
    const params = new URLSearchParams();
    params.set('include_historical', String(includeHistorical.value));
    if (activeAsOf.value) params.set('as_of', activeAsOf.value);
    if (props.focusedEntityId) params.set('entity_id', props.focusedEntityId);

    const res = await request<GraphSnapshotResponse>(`/api/v1/memory/graph?${params.toString()}`);
    rawNodes.value = res.nodes;
    rawEdges.value = res.edges;
    facts.value = res.facts;
    timelinePoints.value = res.timeline_points;
    if (isLive.value) {
      sliderIndex.value = res.timeline_points.length;
    }
    emit('snapshot-loaded', res);
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    loading.value = false;
  }
}

function onSliderInput(ev: Event) {
  const val = Number((ev.target as HTMLInputElement).value);
  sliderIndex.value = val;
  isLive.value = val >= timelinePoints.value.length;
  void loadGraph();
}

function jumpToLive() {
  isLive.value = true;
  sliderIndex.value = timelinePoints.value.length;
  void loadGraph();
}

function toggleHistorical() {
  includeHistorical.value = !includeHistorical.value;
  void loadGraph();
}

function onNodeClick(ev: NodeMouseEvent) {
  const found = rawNodes.value.find((n) => n.id === ev.node.id) ?? null;
  emit('select-entity', found);
}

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

      <div class="kg-type-chips">
        <button
          v-for="t in entityTypes"
          :key="t"
          type="button"
          class="type-chip mono"
          :class="{ active: typeFilter === t }"
          @click="typeFilter = t"
        >
          {{ t }}
        </button>
      </div>

      <div class="row">
        <BaseButton
          size="sm"
          :variant="includeHistorical ? 'secondary' : 'ghost'"
          @click="toggleHistorical"
        >
          {{ includeHistorical ? 'History: On' : 'History: Off' }}
        </BaseButton>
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
        :min-zoom="0.3"
        :max-zoom="1.6"
        :nodes-connectable="false"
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

      <!-- Floating Bottom Bi-Temporal Scrubber -->
      <div class="kg-scrubber">
        <div class="row">
          <Clock :size="13" />
          <BaseBadge :tone="isLive ? 'online' : 'working'" data-testid="timeline-readout">
            {{ displayTimestamp }}
          </BaseBadge>
        </div>
        <span class="mono muted bound">
          {{ timelinePoints[0] ? timelinePoints[0].slice(0, 10) : '—' }}
        </span>
        <input
          type="range"
          class="timeline-slider"
          :min="0"
          :max="timelinePoints.length"
          :value="sliderIndex"
          :disabled="timelinePoints.length === 0"
          aria-label="Bi-temporal as-of timeline slider"
          data-testid="bitemporal-slider"
          @input="onSliderInput"
        />
        <span class="mono muted bound">Now</span>
        <BaseButton v-if="!isLive" size="sm" variant="primary" @click="jumpToLive">
          Live
        </BaseButton>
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
  flex-wrap: wrap;
}
.kg-search-box {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 8px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  min-width: 165px;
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
.kg-type-chips {
  display: flex;
  align-items: center;
  gap: 4px;
  flex: 1;
  flex-wrap: wrap;
}
.type-chip {
  padding: 3px 8px;
  font-size: 11px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-secondary);
  cursor: pointer;
}
.type-chip.active {
  border-color: var(--accent-primary);
  color: var(--accent-primary);
  background: var(--bg-elevated);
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
  stroke: var(--accent-primary);
}
.kg-canvas :deep(.kg-edge-inactive path) {
  stroke: var(--border-subtle);
  stroke-dasharray: 4 4;
}
.kg-canvas :deep(.vue-flow__edge-text) {
  fill: var(--text-secondary);
  font-size: 10px;
}
.kg-canvas :deep(.vue-flow__edge-textbg) {
  fill: var(--bg-surface);
}
</style>
