<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import {
  Activity,
  Bot,
  Brain,
  CheckSquare,
  Clock,
  Compass,
  Map,
  Moon,
  QrCode,
  Search,
  Settings,
  Store,
  Sun,
  Wrench,
} from 'lucide-vue-next';
import { useVillageWs } from '@/composables/useVillageWs';
import { useAuthStore } from '@/stores/auth';
import { useUiStore } from '@/stores/ui';

const props = defineProps<{ open: boolean }>();
const emit = defineEmits<{
  (e: 'close'): void;
  (e: 'open-qr'): void;
}>();

const router = useRouter();
const auth = useAuthStore();
const ui = useUiStore();
const ws = useVillageWs();

const query = ref('');
const selectedIndex = ref(0);
const inputEl = ref<HTMLInputElement | null>(null);

interface CommandItem {
  id: string;
  label: string;
  section: 'Navigation' | 'Agents' | 'Actions';
  hint?: string;
  icon: unknown;
  run: () => void;
}

const allItems = computed<CommandItem[]>(() => {
  const nav: CommandItem[] = [
    { id: 'nav-hq', label: 'HQ & Village', section: 'Navigation', hint: '/', icon: Map, run: () => void router.push('/') },
    { id: 'nav-schedules', label: 'Clock & Reminders', section: 'Navigation', hint: '/schedules', icon: Clock, run: () => void router.push('/schedules') },
    { id: 'nav-obs', label: 'Observability', section: 'Navigation', hint: '/observability', icon: Activity, run: () => void router.push('/observability') },
    { id: 'nav-memory', label: 'Memory Vault & Graph', section: 'Navigation', hint: '/memory', icon: Brain, run: () => void router.push('/memory') },
    { id: 'nav-map', label: 'Places & Map', section: 'Navigation', hint: '/map', icon: Map, run: () => void router.push('/map') },
    { id: 'nav-market', label: 'Marketplace', section: 'Navigation', hint: '/marketplace', icon: Store, run: () => void router.push('/marketplace') },
    { id: 'nav-helpers', label: 'Tool Shed', section: 'Navigation', hint: '/helpers', icon: Wrench, run: () => void router.push('/helpers') },
    { id: 'nav-settings', label: 'Settings', section: 'Navigation', hint: '/settings', icon: Settings, run: () => void router.push('/settings') },
  ];
  if (!auth.isChild) {
    nav.splice(1, 0,
      {
        id: 'nav-approvals',
        label: 'Approvals (HITL)',
        section: 'Navigation',
        hint: '/approvals',
        icon: CheckSquare,
        run: () => void router.push('/approvals'),
      },
      {
        id: 'nav-workflows',
        label: 'Workflows (Scouts)',
        section: 'Navigation',
        hint: '/workflows',
        icon: Compass,
        run: () => void router.push('/workflows'),
      },
    );
  }

  const agents: CommandItem[] = ws.agents.value
    .filter(
      (a) =>
        a.category !== 'minion' && a.category !== 'scout' && a.category !== 'soul_planner',
    )
    .map((a) => ({
      id: `agent-${a.id}`,
      label: `Chat with ${a.name}`,
      section: 'Agents' as const,
      hint: a.status,
      icon: Bot,
      run: () => void router.push({ path: '/', query: { agent: a.id } }),
    }));

  const actions: CommandItem[] = [
    {
      id: 'act-theme',
      label: ui.theme === 'dark' ? 'Switch to Light Theme' : 'Switch to Dark Theme',
      section: 'Actions',
      icon: ui.theme === 'dark' ? Sun : Moon,
      run: () => ui.toggleTheme(),
    },
    {
      id: 'act-qr',
      label: 'Pair Mobile Device (QR)',
      section: 'Actions',
      icon: QrCode,
      run: () => emit('open-qr'),
    },
  ];

  return [...nav, ...agents, ...actions];
});

const filtered = computed(() => {
  const q = query.value.trim().toLowerCase();
  if (!q) return allItems.value;
  return allItems.value.filter(
    (item) =>
      item.label.toLowerCase().includes(q) ||
      item.section.toLowerCase().includes(q) ||
      (item.hint ?? '').toLowerCase().includes(q),
  );
});

watch(filtered, () => {
  selectedIndex.value = 0;
});

watch(
  () => props.open,
  async (isOpen) => {
    if (isOpen) {
      query.value = '';
      selectedIndex.value = 0;
      await nextTick();
      inputEl.value?.focus();
    }
  },
);

function execute(item: CommandItem | undefined) {
  if (!item) return;
  emit('close');
  item.run();
}

function onKeydown(e: KeyboardEvent) {
  if (!props.open) return;
  if (e.key === 'Escape') {
    e.preventDefault();
    emit('close');
  } else if (e.key === 'ArrowDown') {
    e.preventDefault();
    if (filtered.value.length > 0) {
      selectedIndex.value = (selectedIndex.value + 1) % filtered.value.length;
    }
  } else if (e.key === 'ArrowUp') {
    e.preventDefault();
    if (filtered.value.length > 0) {
      selectedIndex.value = (selectedIndex.value - 1 + filtered.value.length) % filtered.value.length;
    }
  } else if (e.key === 'Enter') {
    e.preventDefault();
    execute(filtered.value[selectedIndex.value]);
  }
}

onMounted(() => window.addEventListener('keydown', onKeydown));
onUnmounted(() => window.removeEventListener('keydown', onKeydown));
</script>

<template>
  <Teleport to="body">
    <Transition name="cmd-fade">
      <div
        v-if="open"
        class="cmd-scrim"
        role="dialog"
        aria-modal="true"
        aria-label="Quick switcher"
        @click.self="emit('close')"
      >
        <div class="cmd-box">
          <div class="cmd-input-row">
            <Search :size="16" class="cmd-search-icon" />
            <input
              ref="inputEl"
              v-model="query"
              type="text"
              class="cmd-input"
              placeholder="Jump to view, bot chat, or action..."
              aria-label="Search commands"
            />
            <kbd class="cmd-kbd">Esc</kbd>
          </div>

          <div class="cmd-list" role="listbox">
            <div v-if="filtered.length === 0" class="cmd-empty muted">
              No matching commands
            </div>
            <button
              v-for="(item, idx) in filtered"
              :key="item.id"
              type="button"
              class="cmd-item"
              :class="{ active: idx === selectedIndex }"
              role="option"
              :aria-selected="idx === selectedIndex"
              @mouseenter="selectedIndex = idx"
              @click="execute(item)"
            >
              <component :is="item.icon" :size="15" class="cmd-item-icon" />
              <span class="cmd-item-label">{{ item.label }}</span>
              <span v-if="item.hint" class="cmd-item-hint mono">{{ item.hint }}</span>
              <span class="cmd-item-section">{{ item.section }}</span>
            </button>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.cmd-scrim {
  position: fixed;
  inset: 0;
  background: var(--scrim-bg);
  backdrop-filter: blur(2px);
  display: flex;
  align-items: flex-start;
  justify-content: center;
  padding-top: 14vh;
  padding-inline: var(--space-4);
  z-index: var(--z-modal);
}
.cmd-box {
  width: min(540px, 100%);
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-md);
  overflow: hidden;
}
.cmd-input-row {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-3) var(--space-4);
  border-bottom: 1px solid var(--border-subtle);
}
.cmd-search-icon {
  color: var(--text-secondary);
  flex-shrink: 0;
}
.cmd-input {
  flex: 1;
  border: none;
  background: transparent;
  color: var(--text-primary);
  font-size: var(--text-sm);
  outline: none;
}
.cmd-input:hover,
.cmd-input:focus,
.cmd-input:focus-visible {
  border: none;
  outline: none;
  box-shadow: none;
}
.cmd-kbd {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--text-secondary);
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  padding: 2px 6px;
}
.cmd-list {
  max-height: 320px;
  overflow: auto;
  padding: var(--space-2);
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.cmd-empty {
  padding: var(--space-6) var(--space-4);
  text-align: center;
}
.cmd-item {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  width: 100%;
  text-align: left;
  border: none;
  background: transparent;
  color: var(--text-primary);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  cursor: pointer;
  font-size: var(--text-sm);
  transition: background var(--transition-fast);
}
.cmd-item.active {
  background: var(--accent-soft);
  color: var(--accent-primary);
}
.cmd-item-icon {
  flex-shrink: 0;
  opacity: 0.85;
}
.cmd-item-label {
  flex: 1;
}
.cmd-item-hint {
  font-size: var(--text-xs);
  color: var(--text-secondary);
}
.cmd-item-section {
  font-size: 11px;
  color: var(--text-secondary);
  background: var(--bg-elevated);
  padding: 1px 6px;
  border-radius: var(--radius-sm);
}

.cmd-fade-enter-active,
.cmd-fade-leave-active {
  transition: opacity var(--transition-fast);
}
.cmd-fade-enter-from,
.cmd-fade-leave-to {
  opacity: 0;
}
</style>
