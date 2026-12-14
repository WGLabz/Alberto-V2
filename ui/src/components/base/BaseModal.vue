<script setup lang="ts">
import { nextTick, onMounted, onUnmounted, ref, useId, watch } from 'vue';
import { X } from 'lucide-vue-next';
import BaseButton from './BaseButton.vue';

const props = withDefaults(
  defineProps<{
    open: boolean;
    title: string;
    destructive?: boolean;
    size?: 'md' | 'lg' | 'xl';
  }>(),
  { destructive: false, size: 'md' },
);

const emit = defineEmits<{ (e: 'close'): void }>();

const titleId = useId();
const boxEl = ref<HTMLElement | null>(null);
let previousFocus: HTMLElement | null = null;

function getFocusable(): HTMLElement[] {
  if (!boxEl.value) return [];
  return Array.from(
    boxEl.value.querySelectorAll<HTMLElement>(
      'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
    ),
  );
}

function onKeydown(e: KeyboardEvent) {
  if (!props.open) return;
  if (e.key === 'Escape') {
    e.stopPropagation();
    emit('close');
    return;
  }
  if (e.key === 'Tab') {
    const focusables = getFocusable();
    if (focusables.length === 0) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  }
}

watch(
  () => props.open,
  async (isOpen) => {
    if (isOpen) {
      previousFocus = document.activeElement as HTMLElement | null;
      await nextTick();
      const bodyInput = boxEl.value?.querySelector<HTMLElement>(
        '.modal-body input:not([disabled]), .modal-body textarea:not([disabled]), .modal-body select:not([disabled])',
      );
      if (bodyInput) {
        bodyInput.focus();
      } else {
        boxEl.value?.focus();
      }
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
    <Transition name="modal-fade">
      <div
        v-if="open"
        class="modal-scrim"
        role="dialog"
        aria-modal="true"
        :aria-labelledby="titleId"
        @click.self="emit('close')"
      >
        <div ref="boxEl" class="modal-box" :class="[`size-${size}`, { destructive }]" tabindex="-1">
          <header class="modal-head">
            <h3 :id="titleId" class="modal-title">{{ title }}</h3>
            <BaseButton variant="ghost" size="sm" aria-label="Close" @click="emit('close')">
              <X :size="16" />
            </BaseButton>
          </header>
          <div class="modal-body">
            <slot />
          </div>
          <footer v-if="$slots.footer" class="modal-foot">
            <slot name="footer" />
          </footer>
        </div>
      </div>
    </Transition>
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
  backdrop-filter: blur(2px);
}
.modal-box {
  width: min(520px, 100%);
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-md);
  overflow: hidden;
  outline: none;
}
.modal-box.size-lg {
  width: min(740px, 100%);
}
.modal-box.size-xl {
  width: min(880px, 100%);
}
.modal-box.destructive {
  border-color: var(--status-danger);
}
.modal-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 14px;
  border-bottom: 1px solid var(--border-subtle);
}
.modal-title {
  font-size: var(--text-base);
  font-weight: 600;
}
.modal-body {
  padding: 14px;
  max-height: 75vh;
  overflow: auto;
}
.modal-foot {
  padding: 10px 14px;
  border-top: 1px solid var(--border-subtle);
  display: flex;
  justify-content: flex-end;
  gap: var(--space-2);
}

.modal-fade-enter-active,
.modal-fade-leave-active {
  transition: opacity var(--transition-base);
}
.modal-fade-enter-active .modal-box,
.modal-fade-leave-active .modal-box {
  transition: transform var(--transition-base), opacity var(--transition-base);
}
.modal-fade-enter-from,
.modal-fade-leave-to {
  opacity: 0;
}
.modal-fade-enter-from .modal-box,
.modal-fade-leave-to .modal-box {
  transform: translateY(8px) scale(0.98);
  opacity: 0;
}
</style>
