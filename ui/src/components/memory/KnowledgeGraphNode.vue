<script setup lang="ts">
import { computed } from 'vue';
import { Handle, Position } from '@vue-flow/core';
import {
  Bot,
  Building2,
  Calendar,
  Cpu,
  FolderKanban,
  GitBranch,
  MapPin,
  Plug,
  Sliders,
  Sparkles,
  User,
  Wrench,
  Zap,
} from 'lucide-vue-next';
import { entityTypeColor } from './entityTypeColors';

export interface KGNodeData {
  id: string;
  label: string;
  entity_type: string;
  summary: string;
  fact_count: number;
  active_fact_count: number;
  selected?: boolean;
  focused?: boolean;
  dimmed?: boolean;
  highlighted?: boolean;
}

const props = defineProps<{ data: KGNodeData }>();

const typeMeta = computed(() => {
  const raw = props.data.entity_type || 'Entity';
  const t = raw.toLowerCase();
  const accent = entityTypeColor(raw);
  if (t === 'person') return { icon: User, accent };
  if (t === 'device') return { icon: Cpu, accent };
  if (t === 'area' || t === 'zone' || t === 'place') return { icon: MapPin, accent };
  if (t === 'agent' || t === 'minion' || t === 'scout') return { icon: Bot, accent };
  if (t === 'integration' || t === 'integrationdigest') return { icon: Plug, accent };
  if (t === 'automation') return { icon: Zap, accent };
  if (t === 'event') return { icon: Calendar, accent };
  if (t === 'project') return { icon: FolderKanban, accent };
  if (t === 'organization') return { icon: Building2, accent };
  if (t === 'system' || t === 'systemstatus') return { icon: Cpu, accent };
  if (t === 'tool' || t === 'helper') return { icon: Wrench, accent };
  if (t === 'decision') return { icon: GitBranch, accent };
  if (t === 'preference') return { icon: Sliders, accent };
  return { icon: Sparkles, accent };
});
</script>

<template>
  <div
    class="kg-pill"
    :class="{
      'is-selected': data.selected,
      'is-focused': data.focused,
      'is-highlighted': data.highlighted,
      'is-dim': data.dimmed || data.active_fact_count === 0,
    }"
    :style="{ '--node-accent': typeMeta.accent }"
  >
    <Handle type="target" :position="Position.Top" class="kg-handle" />
    <span class="kg-avatar">
      <component :is="typeMeta.icon" :size="13" />
    </span>
    <div class="kg-body">
      <div class="kg-label">{{ data.label }}</div>
      <div class="kg-meta">
        <span class="kg-type">{{ data.entity_type }}</span>
        <span v-if="data.active_fact_count > 0" class="kg-count mono">
          · {{ data.active_fact_count }}
        </span>
      </div>
    </div>
    <Handle type="source" :position="Position.Bottom" class="kg-handle" />
  </div>
</template>

<style scoped>
.kg-pill {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 140px;
  max-width: 210px;
  padding: 6px 10px 6px 7px;
  background: var(--bg-surface);
  border: 1px solid var(--node-accent, var(--border-subtle));
  border-radius: 999px;
  color: var(--text-primary);
  cursor: pointer;
}
.kg-pill:hover,
.kg-pill.is-highlighted {
  border-color: var(--node-accent, var(--accent-primary));
}
.kg-pill.is-selected,
.kg-pill.is-focused {
  border-width: 2px;
  border-color: var(--node-accent, var(--accent-primary));
  background: var(--bg-elevated);
}
.kg-pill.is-dim {
  opacity: 0.22;
}
.kg-avatar {
  width: 26px;
  height: 26px;
  border-radius: 50%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  color: #ffffff;
  background: var(--node-accent, var(--accent-primary));
}
.kg-body {
  min-width: 0;
  flex: 1;
}
.kg-label {
  font-size: 12px;
  font-weight: 600;
  line-height: 1.2;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.kg-meta {
  display: flex;
  align-items: center;
  gap: 3px;
  margin-top: 1px;
  font-size: 10px;
  line-height: 1.1;
}
.kg-type {
  font-weight: 600;
  color: var(--node-accent, var(--text-secondary));
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.kg-count {
  color: var(--text-muted);
  flex-shrink: 0;
}
.kg-handle {
  width: 4px;
  height: 4px;
  background: transparent;
  border: none;
  opacity: 0;
  pointer-events: none;
}
</style>
