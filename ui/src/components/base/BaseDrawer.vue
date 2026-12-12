<script setup lang="ts">
import { nextTick, onMounted, onUnmounted, ref, useId, watch } from 'vue';
import { X } from 'lucide-vue-next';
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

const titleId = useId();
const panelEl = ref<HTMLElement | null>(null);
let previousFocus: HTMLElement | null = null;

function onKeydown(e: KeyboardEvent) {
  if (props.open && e.key === 'Escape') {
    e.stopPropagation();
    emit('close');
  }
}

watch(
  () => props.open,
  async (isOpen) => {
    if (isOpen) {
      previousFocus = document.activeElement as HTMLElement | null;
      await nextTick();
      panelEl.value?.focus();
    } else if (previousFocus) {
      previousFocus.focus();
      previousFocus = null;
    }
  },
);

onMounted(() => window.addEventListener('keydown', onKeydown));
onUnmounted(() => window.removeEventListener('keydown', onKeydown));
</script>

<template>
  <Teleport to="body">
    <Transition name="drawer-slide">
      <div v-if="open" class="drawer-scrim" @click.self="emit('close')">
        <aside
          ref="panelEl"
          class="drawer-panel"
          :style="{ width }"
          role="dialog"
          aria-modal="true"
          :aria-labelledby="titleId"
          tabindex="-1"
        >
          <header class="drawer-head">
            <h3 :id="titleId" class="drawer-title">{{ title }}</h3>
            <BaseButton variant="ghost" size="sm" aria-label="Close drawer" @click="emit('close')">
              <X :size="16" />
            </BaseButton>
          </header>
          <div class="drawer-body">
            <slot />
          </div>
        </aside>
      </div>
    </Transition>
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
  backdrop-filter: blur(2px);
}
.drawer-panel {
  max-width: 100vw;
  height: 100vh;
  background: var(--bg-surface);
  border-left: 1px solid var(--border-subtle);
  box-shadow: var(--shadow-md);
  display: flex;
  flex-direction: column;
  outline: none;
}
.drawer-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--space-3) var(--space-4);
  border-bottom: 1px solid var(--border-subtle);
}
.drawer-title {
  font-size: var(--text-base);
  font-weight: 600;
}
.drawer-body {
  flex: 1;
  overflow: auto;
  padding: var(--space-4);
}

.drawer-slide-enter-active,
.drawer-slide-leave-active {
  transition: opacity var(--transition-base);
}
.drawer-slide-enter-active .drawer-panel,
.drawer-slide-leave-active .drawer-panel {
  transition: transform var(--transition-base);
}
.drawer-slide-enter-from,
.drawer-slide-leave-to {
  opacity: 0;
}
.drawer-slide-enter-from .drawer-panel,
.drawer-slide-leave-to .drawer-panel {
  transform: translateX(100%);
}
</style>
