<script setup lang="ts">
withDefaults(
  defineProps<{
    variant?: 'primary' | 'secondary' | 'ghost' | 'danger';
    size?: 'sm' | 'md' | 'lg';
    loading?: boolean;
    disabled?: boolean;
    type?: 'button' | 'submit' | 'reset';
  }>(),
  {
    variant: 'secondary',
    size: 'md',
    loading: false,
    disabled: false,
    type: 'button',
  },
);
</script>

<template>
  <button
    class="base-btn"
    :class="[`v-${variant}`, `s-${size}`]"
    :type="type"
    :disabled="disabled || loading"
  >
    <span v-if="loading" class="spinner" aria-hidden="true" />
    <slot />
  </button>
</template>

<style scoped>
.base-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  border-radius: var(--radius-sm);
  border: 1px solid transparent;
  font-weight: 500;
  cursor: pointer;
  transition: background var(--transition-fast), border-color var(--transition-fast), color var(--transition-fast), transform var(--transition-fast), opacity var(--transition-fast);
  white-space: nowrap;
}
.base-btn:active:not(:disabled) {
  transform: scale(0.985);
}
.base-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.s-sm {
  padding: 3px var(--space-2);
  font-size: var(--text-xs);
  min-height: var(--control-h-sm);
}
.s-md {
  padding: 5px var(--space-3);
  font-size: var(--text-sm);
  min-height: var(--control-h-md);
}
.s-lg {
  padding: 7px var(--space-4);
  font-size: var(--text-base);
  min-height: var(--control-h-lg);
}
.v-primary {
  background: var(--accent-primary);
  color: var(--text-on-accent);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.18), var(--shadow-sm);
}
.v-primary:hover:not(:disabled) {
  background: var(--accent-primary-hover);
}
.v-secondary {
  background: var(--bg-elevated);
  border-color: var(--border-subtle);
  color: var(--text-primary);
  box-shadow: var(--highlight-top), var(--shadow-sm);
}
.v-secondary:hover:not(:disabled) {
  border-color: var(--border-strong);
  background: var(--bg-elevated-hover);
}
.v-ghost {
  background: transparent;
  color: var(--text-secondary);
}
.v-ghost:hover:not(:disabled) {
  background: var(--bg-hover);
  color: var(--text-primary);
}
.v-danger {
  background: var(--status-danger);
  color: var(--text-on-accent);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.16), var(--shadow-sm);
}
.v-danger:hover:not(:disabled) {
  opacity: 0.9;
}
.spinner {
  width: 12px;
  height: 12px;
  border: 2px solid currentColor;
  border-right-color: transparent;
  border-radius: var(--radius-full);
  animation: spin 0.65s linear infinite;
}
@keyframes spin {
  to { transform: rotate(360deg); }
}
</style>
