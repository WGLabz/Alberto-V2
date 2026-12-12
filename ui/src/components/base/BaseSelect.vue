<script setup lang="ts">
withDefaults(
  defineProps<{
    modelValue: string;
    options: Array<{ value: string; label: string }>;
    label?: string;
    error?: string;
    hint?: string;
    disabled?: boolean;
  }>(),
  {
    disabled: false,
  },
);

const emit = defineEmits<{ (e: 'update:modelValue', value: string): void }>();
</script>

<template>
  <label class="field">
    <span v-if="label" class="field-label">{{ label }}</span>
    <select
      class="field-select"
      :class="{ 'has-error': Boolean(error) }"
      :value="modelValue"
      :disabled="disabled"
      @change="emit('update:modelValue', ($event.target as HTMLSelectElement).value)"
    >
      <option v-for="opt in options" :key="opt.value" :value="opt.value">
        {{ opt.label }}
      </option>
    </select>
    <span v-if="error" class="field-error">{{ error }}</span>
    <span v-else-if="hint" class="field-hint">{{ hint }}</span>
  </label>
</template>

<style scoped>
.field {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}
.field-label {
  font-size: var(--text-xs);
  color: var(--text-secondary);
  font-weight: 500;
}
.field-select {
  width: 100%;
  padding: 7px 32px 7px var(--space-3);
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background-color: var(--bg-input);
  color: var(--text-primary);
  font-size: var(--text-sm);
  cursor: pointer;
  transition: border-color var(--transition-fast), box-shadow var(--transition-fast);
}
.field-select:hover:not(:disabled):not(:focus) {
  border-color: var(--border-strong);
}
.field-select:focus {
  outline: none;
  border-color: var(--accent-primary);
  box-shadow: 0 0 0 3px var(--accent-soft);
}
.field-select.has-error {
  border-color: var(--status-danger);
}
.field-error {
  font-size: var(--text-xs);
  color: var(--status-danger);
}
.field-hint {
  font-size: var(--text-xs);
  color: var(--text-secondary);
}
</style>
