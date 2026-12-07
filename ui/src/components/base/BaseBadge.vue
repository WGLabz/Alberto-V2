<script setup lang="ts">
withDefaults(
  defineProps<{
    tone?: 'online' | 'working' | 'approval' | 'offline' | 'danger' | 'neutral';
  }>(),
  {
    tone: 'neutral',
  },
);
</script>

<template>
  <span class="base-badge" :class="`tone-${tone}`">
    <span class="dot" aria-hidden="true" />
    <slot />
  </span>
</template>

<style scoped>
.base-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px var(--space-2);
  border-radius: var(--radius-full);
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
.tone-online { color: var(--status-online); border-color: var(--status-online); }
.tone-working { color: var(--status-working); border-color: var(--status-working); }
.tone-approval { color: var(--status-approval); border-color: var(--status-approval); }
.tone-offline { color: var(--status-offline); border-color: var(--status-offline); }
.tone-danger { color: var(--status-danger); border-color: var(--status-danger); }
</style>
