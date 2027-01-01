<script setup lang="ts">
import { computed, ref } from 'vue';
import KnowledgeGraphExplorer, {
  type GraphFactItem,
  type GraphNodeItem,
  type GraphSnapshotResponse,
} from '@/components/memory/KnowledgeGraphExplorer.vue';

const selectedEntity = ref<GraphNodeItem | null>(null);
const focusedEntityId = ref<string | null>(null);
const facts = ref<GraphFactItem[]>([]);
const nodesById = ref<Record<string, string>>({});

function onSnapshotLoaded(snap: GraphSnapshotResponse) {
  facts.value = snap.facts ?? [];
  const map: Record<string, string> = {};
  for (const n of snap.nodes ?? []) {
    map[n.id] = n.label || n.id;
  }
  nodesById.value = map;
}

function onSelectEntity(entity: GraphNodeItem | null) {
  selectedEntity.value = entity;
}

const selectedFacts = computed(() => {
  const ent = selectedEntity.value;
  if (!ent) return [];
  return facts.value.filter((f) => f.subject_id === ent.id || f.object_id === ent.id);
});

const selectedProps = computed(() => {
  const raw = selectedEntity.value?.properties;
  if (!raw || typeof raw !== 'object') return [];
  return Object.entries(raw).filter(([, v]) => v !== null && v !== undefined && String(v).trim() !== '');
});

function otherNodeName(f: GraphFactItem, selfId: string): string {
  const otherId = f.subject_id === selfId ? f.object_id : f.subject_id;
  return nodesById.value[otherId] || otherId;
}
</script>

<template>
  <div class="graph-embed">
    <KnowledgeGraphExplorer
      :selected-entity-id="selectedEntity?.id ?? null"
      :focused-entity-id="focusedEntityId"
      @select-entity="onSelectEntity"
      @clear-focus="focusedEntityId = null"
      @snapshot-loaded="onSnapshotLoaded"
    />

    <div v-if="selectedEntity" class="entity-sheet" role="dialog" aria-label="Entity details">
      <div class="sheet-head">
        <div class="sheet-title-wrap">
          <strong class="sheet-title">{{ selectedEntity.label }}</strong>
          <span class="sheet-meta">{{ selectedEntity.entity_type }} · {{ selectedFacts.length }} facts</span>
        </div>
        <button type="button" class="close-btn" @click="selectedEntity = null">×</button>
      </div>

      <p v-if="selectedEntity.summary" class="sheet-summary">{{ selectedEntity.summary }}</p>

      <div v-if="selectedProps.length > 0" class="props-wrap">
        <span v-for="[k, v] in selectedProps.slice(0, 10)" :key="k" class="prop-chip">
          {{ k }}: {{ v }}
        </span>
      </div>

      <div class="facts-list">
        <div v-for="f in selectedFacts" :key="f.id" class="fact-row">
          <div class="fact-head">
            <span class="fact-pred">{{ f.predicate }}</span>
            <span class="fact-other">{{ otherNodeName(f, selectedEntity.id) }}</span>
          </div>
          <div v-if="f.statement" class="fact-stmt">{{ f.statement }}</div>
        </div>
        <div v-if="selectedFacts.length === 0" class="empty-facts">No connected facts.</div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.graph-embed {
  position: relative;
  width: 100%;
  height: 100vh;
  height: 100dvh;
  background: var(--bg-canvas);
  overflow: hidden;
}
.entity-sheet {
  position: absolute;
  left: 10px;
  right: 10px;
  bottom: 10px;
  max-height: 46vh;
  overflow-y: auto;
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md, 10px);
  box-shadow: var(--shadow-md);
  padding: 10px 12px;
  z-index: 30;
}
.sheet-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.sheet-title-wrap {
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.sheet-title {
  font-size: 14px;
  color: var(--text-primary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.sheet-meta {
  font-size: 11px;
  color: var(--text-secondary);
}
.close-btn {
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-primary);
  border-radius: 6px;
  width: 28px;
  height: 28px;
  font-size: 16px;
  cursor: pointer;
}
.sheet-summary {
  margin: 6px 0 0;
  font-size: 12px;
  line-height: 1.4;
  color: var(--text-secondary);
}
.props-wrap {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin-top: 8px;
}
.prop-chip {
  font-family: var(--font-mono);
  font-size: 10px;
  padding: 2px 6px;
  border-radius: 4px;
  background: var(--bg-canvas);
  border: 1px solid var(--border-subtle);
  color: var(--text-primary);
}
.facts-list {
  margin-top: 8px;
  border-top: 1px solid var(--border-subtle);
  padding-top: 6px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.fact-row {
  padding-bottom: 6px;
  border-bottom: 1px solid var(--border-subtle);
}
.fact-row:last-child {
  border-bottom: none;
  padding-bottom: 0;
}
.fact-head {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
}
.fact-pred {
  font-family: var(--font-mono);
  font-weight: 600;
  color: var(--accent-primary);
}
.fact-other {
  color: var(--text-secondary);
}
.fact-stmt {
  margin-top: 2px;
  font-size: 12px;
  color: var(--text-primary);
  line-height: 1.35;
}
.empty-facts {
  font-size: 12px;
  color: var(--text-secondary);
}
</style>
