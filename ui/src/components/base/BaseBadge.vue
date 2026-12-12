<script setup lang="ts">
import { computed } from 'vue';

const props = withDefaults(
  defineProps<{
    tone?: 'online' | 'working' | 'approval' | 'offline' | 'danger' | 'neutral';
    dot?: boolean;
  }>(),
  {
    tone: 'neutral',
    dot: undefined,
  },
);

const showDot = computed(() => {
  if (props.dot !== undefined) return props.dot;
  return props.tone === 'online' || props.tone === 'working' || props.tone === 'approval' || props.tone === 'danger';
});
</script>

<template>
  <span class="base-badge tabular" :class="`tone-${tone}`">
    <span v-if="showDot" class="dot" aria-hidden="true" />
    <slot />
  </span>
</template>

<style scoped>
.base-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px var(--space-2);
  border-radius: var(--radius-sm);
  font-size: var(--text-xs);
  font-weight: 500;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-secondary);
}
.dot {
  width: 6px;
  height: 6px;
  border-radius: var(--radius-full);
  background: currentColor;
}
.tone-online {
  color: var(--status-online);
  border-color: color-mix(in srgb, var(--status-online) 32%, transparent);
  background: color-mix(in srgb, var(--status-online) 12%, transparent);
}
.tone-working {
  color: var(--status-working);
  border-color: color-mix(in srgb, var(--status-working) 32%, transparent);
  background: color-mix(in srgb, var(--status-working) 12%, transparent);
}
.tone-approval {
  color: var(--status-approval);
  border-color: color-mix(in srgb, var(--status-approval) 36%, transparent);
  background: color-mix(in srgb, var(--status-approval) 14%, transparent);
}
.tone-offline {
  color: var(--status-offline);
  border-color: var(--border-subtle);
  background: var(--bg-elevated);
}
.tone-danger {
  color: var(--status-danger);
  border-color: color-mix(in srgb, var(--status-danger) 36%, transparent);
  background: color-mix(in srgb, var(--status-danger) 12%, transparent);
}
</style>
