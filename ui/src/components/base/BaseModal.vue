<script setup lang="ts">
import { onMounted, onUnmounted } from 'vue';
import BaseButton from './BaseButton.vue';

const props = withDefaults(
  defineProps<{
    open: boolean;
    title: string;
    destructive?: boolean;
  }>(),
  { destructive: false },
);

const emit = defineEmits<{ (e: 'close'): void }>();

function onKeydown(e: KeyboardEvent) {
  if (props.open && e.key === 'Escape') emit('close');
}
onMounted(() => window.addEventListener('keydown', onKeydown));
onUnmounted(() => window.removeEventListener('keydown', onKeydown));
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="modal-scrim" role="dialog" aria-modal="true" @click.self="emit('close')">
      <div class="modal-box" :class="{ destructive }">
        <header class="modal-head">
          <h3>{{ title }}</h3>
          <BaseButton variant="ghost" size="sm" aria-label="Close" @click="emit('close')">✕</BaseButton>
        </header>
        <div class="modal-body">
          <slot />
        </div>
        <footer v-if="$slots.footer" class="modal-foot">
          <slot name="footer" />
        </footer>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.modal-scrim {
  position: fixed;
  inset: 0;
  background: var(--scrim-bg);
  display: grid;
  place-items: center;
  padding: var(--space-4);
  z-index: var(--z-modal);
}
.modal-box {
  width: min(520px, 100%);
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-md);
  overflow: hidden;
}
.modal-box.destructive {
  border-color: var(--status-danger);
}
.modal-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--space-3) var(--space-4);
  border-bottom: 1px solid var(--border-subtle);
}
.modal-body {
  padding: var(--space-4);
  max-height: 75vh;
  overflow: auto;
}
.modal-foot {
  padding: var(--space-3) var(--space-4);
  border-top: 1px solid var(--border-subtle);
  display: flex;
  justify-content: flex-end;
  gap: var(--space-2);
}
</style>
