<script setup lang="ts">
import { computed, ref } from 'vue';
import { Eye, EyeOff } from 'lucide-vue-next';

const props = withDefaults(
  defineProps<{
    modelValue: string;
    label?: string;
    type?: string;
    placeholder?: string;
    autocomplete?: string;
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

const showPassword = ref(false);
const isPassword = computed(() => props.type === 'password');
const resolvedType = computed(() => (isPassword.value && showPassword.value ? 'text' : props.type));
</script>

<template>
  <label class="field">
    <span v-if="label" class="field-label">{{ label }}</span>
    <div class="field-control">
      <input
        class="field-input"
        :class="{ mono: monospace, 'has-error': Boolean(error), 'has-toggle': isPassword }"
        :type="resolvedType"
        :value="modelValue"
        :placeholder="placeholder"
        :autocomplete="autocomplete"
        :disabled="disabled"
        @input="emit('update:modelValue', ($event.target as HTMLInputElement).value)"
      />
      <button
        v-if="isPassword"
        type="button"
        class="pw-toggle"
        :aria-label="showPassword ? 'Hide password' : 'Show password'"
        @click="showPassword = !showPassword"
      >
        <EyeOff v-if="showPassword" :size="15" />
        <Eye v-else :size="15" />
      </button>
    </div>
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
.field-control {
  position: relative;
  display: flex;
  align-items: center;
}
.field-input {
  width: 100%;
  padding: 7px var(--space-3);
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-input);
  color: var(--text-primary);
  font-size: var(--text-sm);
  transition: border-color var(--transition-fast), box-shadow var(--transition-fast), background var(--transition-fast);
}
.field-input:hover:not(:disabled):not(:focus) {
  border-color: var(--border-strong);
}
.field-input.has-toggle {
  padding-right: 36px;
}
.field-input:focus {
  outline: none;
  border-color: var(--accent-primary);
  box-shadow: 0 0 0 3px var(--accent-soft);
}
.field-input.has-error {
  border-color: var(--status-danger);
}
.field-input.has-error:focus {
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--status-danger) 18%, transparent);
}
.pw-toggle {
  position: absolute;
  right: 6px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
  transition: color var(--transition-fast), background var(--transition-fast);
}
.pw-toggle:hover {
  color: var(--text-primary);
  background: var(--bg-elevated);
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
