<script setup lang="ts">
withDefaults(
  defineProps<{
    modelValue: string;
    label?: string;
    type?: string;
    placeholder?: string;
    error?: string;
    hint?: string;
    monospace?: boolean;
    disabled?: boolean;
  }>(),
  {
    type: 'text',
    monospace: false,
    disabled: false,
  },
);

const emit = defineEmits<{ (e: 'update:modelValue', value: string): void }>();
</script>

<template>
  <label class="field">
    <span v-if="label" class="field-label">{{ label }}</span>
    <input
      class="field-input"
      :class="{ mono: monospace, 'has-error': Boolean(error) }"
      :type="type"
      :value="modelValue"
      :placeholder="placeholder"
      :disabled="disabled"
      @input="emit('update:modelValue', ($event.target as HTMLInputElement).value)"
    />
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
.field-input {
  width: 100%;
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-canvas);
  color: var(--text-primary);
  font-size: var(--text-sm);
  transition: border-color var(--transition-fast);
}
.field-input:focus {
  outline: none;
  border-color: var(--accent-primary);
}
.field-input.has-error {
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
