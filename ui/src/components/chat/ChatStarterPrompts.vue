<script setup lang="ts">
import type { Component } from 'vue';

defineProps<{
  title: string;
  summary: string;
  icon: Component;
  prompts: string[];
  disabled?: boolean;
}>();

const emit = defineEmits<{ (e: 'select', prompt: string): void }>();
</script>

<template>
  <div class="empty-state">
    <div class="empty-icon">
      <component :is="icon" :size="26" />
    </div>
    <h3 class="editorial-title">{{ title }}</h3>
    <p class="muted">{{ summary }}</p>
    <div class="starter-grid">
      <button
        v-for="prompt in prompts"
        :key="prompt"
        type="button"
        class="starter-chip"
        :disabled="disabled"
        @click="emit('select', prompt)"
      >
        {{ prompt }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.empty-icon {
  width: 48px;
  height: 48px;
  border-radius: var(--radius-md);
  background: var(--accent-soft);
  color: var(--accent-primary);
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.starter-grid {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: var(--space-2);
  margin-top: var(--space-2);
  max-width: 520px;
}
.starter-chip {
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-primary);
  font-size: var(--text-xs);
  cursor: pointer;
  transition: border-color var(--transition-fast), background var(--transition-fast);
}
.starter-chip:hover:not(:disabled) {
  border-color: var(--accent-primary);
  background: var(--accent-soft);
}
.starter-chip:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
