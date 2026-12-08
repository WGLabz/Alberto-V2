<script setup lang="ts">
import { computed } from 'vue';
import { Handle, Position } from '@vue-flow/core';
import {
  Building2,
  Cpu,
  FolderKanban,
  GitBranch,
  MapPin,
  Sliders,
  Sparkles,
  User,
  Wrench,
} from 'lucide-vue-next';

export interface KGNodeData {
  id: string;
  label: string;
  entity_type: string;
  summary: string;
  fact_count: number;
  active_fact_count: number;
  selected?: boolean;
  focused?: boolean;
}

const props = defineProps<{ data: KGNodeData }>();

const typeMeta = computed(() => {
  const t = (props.data.entity_type || 'Concept').toLowerCase();
  if (t === 'person') return { icon: User, accent: 'var(--accent-primary)' };
  if (t === 'project') return { icon: FolderKanban, accent: 'var(--status-online)' };
  if (t === 'organization') return { icon: Building2, accent: 'var(--status-working)' };
  if (t === 'place') return { icon: MapPin, accent: 'var(--status-approval)' };
  if (t === 'system') return { icon: Cpu, accent: 'var(--status-working)' };
  if (t === 'tool') return { icon: Wrench, accent: 'var(--accent-primary)' };
  if (t === 'decision') return { icon: GitBranch, accent: 'var(--status-approval)' };
  if (t === 'preference') return { icon: Sliders, accent: 'var(--status-online)' };
  return { icon: Sparkles, accent: 'var(--text-secondary)' };
});
</script>

<template>
  <div
    class="kg-card"
    :class="{
      'is-selected': data.selected,
      'is-focused': data.focused,
      'is-dim': data.active_fact_count === 0,
    }"
    :style="{ '--node-accent': typeMeta.accent }"
  >
    <Handle type="target" :position="Position.Top" class="kg-handle" />
    <div class="kg-card-head">
      <span class="kg-icon">
        <component :is="typeMeta.icon" :size="13" />
      </span>
      <span class="kg-type mono">{{ data.entity_type }}</span>
      <span class="kg-count mono" :title="`${data.active_fact_count} active / ${data.fact_count} total facts`">
        {{ data.active_fact_count }}/{{ data.fact_count }}
      </span>
    </div>
    <div class="kg-label">{{ data.label }}</div>
    <div v-if="data.summary" class="kg-summary">{{ data.summary }}</div>
    <Handle type="source" :position="Position.Bottom" class="kg-handle" />
  </div>
</template>

<style scoped>
.kg-card {
  min-width: 158px;
  max-width: 210px;
  padding: 8px 10px;
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-top: 3px solid var(--node-accent, var(--accent-primary));
  border-radius: var(--radius-sm);
  box-shadow: var(--shadow-sm);
  color: var(--text-primary);
  cursor: pointer;
  transition: border-color var(--transition-fast), box-shadow var(--transition-fast), transform var(--transition-fast);
}
.kg-card:hover {
  border-color: var(--node-accent, var(--accent-primary));
  transform: translateY(-1px);
}
.kg-card.is-selected {
  border-color: var(--accent-primary);
  box-shadow: 0 0 0 2px rgba(79, 140, 255, 0.28);
}
.kg-card.is-focused {
  box-shadow: 0 0 0 2px rgba(46, 160, 67, 0.35);
}
.kg-card.is-dim {
  opacity: 0.56;
}
.kg-card-head {
  display: flex;
  align-items: center;
  gap: 5px;
  margin-bottom: 4px;
}
.kg-icon {
  display: inline-flex;
  align-items: center;
  color: var(--node-accent, var(--accent-primary));
}
.kg-type {
  font-size: 10px;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--text-secondary);
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.kg-count {
  font-size: 10px;
  padding: 1px 5px;
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  color: var(--text-secondary);
}
.kg-label {
  font-size: var(--text-sm);
  font-weight: 600;
  line-height: 1.25;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.kg-summary {
  margin-top: 3px;
  font-size: 11px;
  color: var(--text-secondary);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.kg-handle {
  width: 6px;
  height: 6px;
  background: var(--border-subtle);
  border: none;
  opacity: 0.4;
}
</style>
