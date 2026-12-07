<script setup lang="ts">
import { onMounted, onUnmounted } from 'vue';
import BaseButton from './BaseButton.vue';

const props = withDefaults(
  defineProps<{
    open: boolean;
    title: string;
    width?: string;
  }>(),
  { width: '420px' },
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
    <div v-if="open" class="drawer-scrim" @click.self="emit('close')">
      <aside class="drawer-panel" :style="{ width }" role="dialog" aria-modal="true">
        <header class="drawer-head">
          <h3>{{ title }}</h3>
          <BaseButton variant="ghost" size="sm" aria-label="Close drawer" @click="emit('close')">✕</BaseButton>
        </header>
        <div class="drawer-body">
          <slot />
        </div>
      </aside>
    </div>
  </Teleport>
</template>

<style scoped>
.drawer-scrim {
  position: fixed;
  inset: 0;
  background: var(--scrim-bg);
  display: flex;
  justify-content: flex-end;
  z-index: var(--z-drawer);
}
.drawer-panel {
  max-width: 100vw;
  height: 100vh;
  background: var(--bg-surface);
  border-left: 1px solid var(--border-subtle);
  box-shadow: var(--shadow-md);
  display: flex;
  flex-direction: column;
}
.drawer-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--space-3) var(--space-4);
  border-bottom: 1px solid var(--border-subtle);
}
.drawer-body {
  flex: 1;
  overflow: auto;
  padding: var(--space-4);
}
</style>
