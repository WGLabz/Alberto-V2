<script setup lang="ts">
withDefaults(
  defineProps<{
    elevated?: boolean;
    interactive?: boolean;
    padding?: 'sm' | 'md' | 'lg';
  }>(),
  {
    elevated: false,
    interactive: false,
    padding: 'md',
  },
);
</script>

<template>
  <div class="base-card" :class="[`p-${padding}`, { elevated, interactive }]">
    <slot />
  </div>
</template>

<style scoped>
.base-card {
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  box-shadow: var(--highlight-top), var(--shadow-sm);
}
.base-card.elevated {
  background: var(--bg-elevated);
}
.base-card.interactive {
  cursor: pointer;
  transition: border-color var(--transition-fast), transform var(--transition-fast), box-shadow var(--transition-fast);
}
.base-card.interactive:hover {
  border-color: var(--accent-primary);
  box-shadow: var(--shadow-md);
  transform: translateY(-1px);
}
.p-sm { padding: var(--space-2); }
.p-md { padding: var(--space-3); }
.p-lg { padding: var(--space-4); }
</style>
