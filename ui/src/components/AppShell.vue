<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import {
  Activity,
  AlertCircle,
  Bell,
  Brain,
  CheckCircle2,
  CheckSquare,
  Clock,
  Compass,
  Info,
  LogOut,
  Map,
  MapPin,
  Menu,
  Moon,
  QrCode,
  Search,
  Settings,
  Sparkles,
  Store,
  Sun,
  Wrench,
  X,
} from 'lucide-vue-next';
import BaseBadge from './base/BaseBadge.vue';
import BaseButton from './base/BaseButton.vue';
import CommandPalette from './CommandPalette.vue';
import NotificationCenter from './NotificationCenter.vue';
import QrPairModal from './QrPairModal.vue';
import { useApi } from '@/composables/useApi';
import { useAuthStore } from '@/stores/auth';
import { useUiStore } from '@/stores/ui';

defineProps<{
  hubConnected?: boolean;
  pendingApprovalCount?: number;
}>();

const route = useRoute();
const router = useRouter();
const auth = useAuthStore();
const ui = useUiStore();
const { request } = useApi();
const qrOpen = ref(false);
const cmdOpen = ref(false);

const allNavItems = [
  { name: 'village', path: '/', label: 'HQ & Village', icon: Map, hideForChild: false },
  { name: 'attention', path: '/attention', label: 'Attention Hub', icon: Bell, hideForChild: false },
  { name: 'approvals', path: '/approvals', label: 'Approvals', icon: CheckSquare, hideForChild: true },
  { name: 'workflows', path: '/workflows', label: 'Workflows', icon: Compass, hideForChild: true },
  { name: 'schedules', path: '/schedules', label: 'Reminders', icon: Clock, hideForChild: false },
  { name: 'agents', path: '/agents', label: 'Agents', icon: Sparkles, hideForChild: true },
  { name: 'memory', path: '/memory', label: 'Memory', icon: Brain, hideForChild: false },
  { name: 'map', path: '/map', label: 'Places & Map', icon: MapPin, hideForChild: false },
  { name: 'marketplace', path: '/marketplace', label: 'Marketplace', icon: Store, hideForChild: false },
  { name: 'helpers', path: '/helpers', label: 'Tool Shed', icon: Wrench, hideForChild: false },
];
const navItems = computed(() =>
  allNavItems.filter((item) => !(item.hideForChild && auth.isChild)),
);

const bottomNavItems = [
  { name: 'observability', path: '/observability', label: 'Observability', icon: Activity },
  { name: 'settings', path: '/settings', label: 'Settings', icon: Settings },
];

const viewTitle = computed(() => String(route.meta.title ?? 'Alberto v2'));

function onGlobalKeydown(e: KeyboardEvent) {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault();
    cmdOpen.value = !cmdOpen.value;
  }
}

onMounted(() => window.addEventListener('keydown', onGlobalKeydown));
onUnmounted(() => window.removeEventListener('keydown', onGlobalKeydown));

async function handleLogout() {
  const sid = auth.session?.id;
  if (sid) {
    try {
      await request(`/api/v1/auth/sessions/${encodeURIComponent(sid)}`, { method: 'DELETE' });
    } catch {
      // Best-effort server-side revocation
    }
  }
  auth.clear();
  void router.push({ name: 'login' });
}
</script>

<template>
  <div class="app-shell" :class="{ 'sidebar-expanded': ui.sidebarExpanded }">
    <header class="topbar">
      <div class="row">
        <BaseButton
          variant="ghost"
          size="sm"
          aria-label="Toggle sidebar"
          @click="ui.toggleSidebar()"
        >
          <Menu :size="18" />
        </BaseButton>
        <strong class="view-title editorial-title">{{ viewTitle }}</strong>
      </div>

      <div class="row">
        <button
          type="button"
          class="cmd-trigger"
          aria-label="Open quick switcher"
          data-testid="cmd-palette-trigger"
          @click="cmdOpen = true"
        >
          <Search :size="13" />
          <span class="cmd-trigger-text">Quick jump</span>
          <kbd class="cmd-trigger-kbd">⌘K</kbd>
        </button>

        <BaseBadge v-if="auth.currentUser" tone="neutral" class="hide-sm" data-testid="user-badge">
          {{ auth.currentUser.display_name }} · {{ auth.currentUser.role }}
        </BaseBadge>

        <BaseBadge :tone="hubConnected ? 'online' : 'offline'">
          {{ hubConnected ? 'Hub Live' : 'Hub Sync' }}
        </BaseBadge>

        <NotificationCenter v-if="!auth.isChild" :pending-approval-count="pendingApprovalCount" />

        <BaseButton
          variant="ghost"
          size="sm"
          aria-label="Toggle theme"
          data-testid="theme-toggle"
          @click="ui.toggleTheme()"
        >
          <Sun v-if="ui.theme === 'dark'" :size="16" />
          <Moon v-else :size="16" />
        </BaseButton>

        <BaseButton
          variant="ghost"
          size="sm"
          aria-label="Pair Mobile QR"
          data-testid="qr-pair-btn"
          @click="qrOpen = true"
        >
          <QrCode :size="16" />
        </BaseButton>

        <BaseButton
          variant="ghost"
          size="sm"
          aria-label="Sign out"
          @click="handleLogout"
        >
          <LogOut :size="16" />
        </BaseButton>
      </div>
    </header>

    <aside class="sidebar" aria-label="Main navigation">
      <RouterLink
        v-for="item in navItems"
        :key="item.name"
        :to="item.path"
        class="nav-item"
        :class="{ active: route.name === item.name }"
        :title="item.label"
      >
        <component :is="item.icon" :size="20" class="nav-icon" />
        <span v-if="ui.sidebarExpanded" class="nav-label">{{ item.label }}</span>
        <span
          v-if="item.name === 'approvals' && (pendingApprovalCount ?? 0) > 0"
          class="nav-badge"
          :class="{ compact: !ui.sidebarExpanded }"
        >
          {{ pendingApprovalCount }}
        </span>
        <span
          v-if="item.name === 'attention' && ui.unreadAttentionCount > 0"
          class="nav-badge"
          :class="{ compact: !ui.sidebarExpanded }"
        >
          {{ ui.unreadAttentionCount }}
        </span>
      </RouterLink>

      <div class="nav-bottom-group">
        <RouterLink
          v-for="item in bottomNavItems"
          :key="item.name"
          :to="item.path"
          class="nav-item"
          :class="{ active: route.name === item.name }"
          :title="item.label"
        >
          <component :is="item.icon" :size="20" class="nav-icon" />
          <span v-if="ui.sidebarExpanded" class="nav-label">{{ item.label }}</span>
        </RouterLink>
      </div>
    </aside>

    <main class="main-content">
      <slot />
    </main>

    <QrPairModal :open="qrOpen" @close="qrOpen = false" />
    <CommandPalette :open="cmdOpen" @close="cmdOpen = false" @open-qr="qrOpen = true" />

    <div class="toast-stack" role="status" aria-live="polite">
      <TransitionGroup name="toast-slide">
        <div
          v-for="t in ui.toasts"
          :key="t.id"
          class="toast"
          :class="`toast-${t.tone}`"
        >
          <CheckCircle2 v-if="t.tone === 'success'" :size="15" class="toast-icon" />
          <AlertCircle v-else-if="t.tone === 'danger'" :size="15" class="toast-icon" />
          <Info v-else :size="15" class="toast-icon" />
          <span class="toast-text">{{ t.message }}</span>
          <button
            type="button"
            class="toast-close"
            aria-label="Dismiss notification"
            @click="ui.dismissToast(t.id)"
          >
            <X :size="13" />
          </button>
        </div>
      </TransitionGroup>
    </div>
  </div>
</template>

<style scoped>
.view-title {
  font-size: var(--text-lg);
}
.cmd-trigger {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  height: 28px;
  padding: 0 var(--space-2);
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-canvas);
  color: var(--text-secondary);
  font-size: var(--text-xs);
  cursor: pointer;
  transition: border-color var(--transition-fast), color var(--transition-fast);
}
.cmd-trigger:hover {
  border-color: var(--border-strong);
  color: var(--text-primary);
}
.cmd-trigger-kbd {
  font-family: var(--font-mono);
  font-size: 10px;
  padding: 1px 4px;
  border-radius: 4px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
}
@media (max-width: 760px) {
  .cmd-trigger-text {
    display: none;
  }
}
.nav-item {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-2);
  border-radius: var(--radius-sm);
  color: var(--text-secondary);
  position: relative;
  transition: background var(--transition-fast), color var(--transition-fast);
}
.nav-item:hover {
  background: var(--bg-elevated);
  color: var(--text-primary);
}
.nav-item.active {
  background: var(--accent-soft);
  color: var(--accent-primary);
}
.nav-badge {
  margin-left: auto;
  min-width: 18px;
  height: 18px;
  padding: 0 5px;
  border-radius: var(--radius-sm);
  background: var(--status-approval);
  color: var(--text-on-approval);
  font-size: 10px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.nav-badge.compact {
  position: absolute;
  top: 2px;
  right: 2px;
  margin-left: 0;
  min-width: 14px;
  height: 14px;
  padding: 0 3px;
  font-size: 9px;
}
.nav-bottom-group {
  margin-top: auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}
.nav-item.active::before {
  content: '';
  position: absolute;
  left: -8px;
  top: 7px;
  bottom: 7px;
  width: 2px;
  border-radius: var(--radius-full);
  background: var(--accent-primary);
}
.nav-icon {
  flex-shrink: 0;
}
.nav-label {
  font-size: var(--text-sm);
  white-space: nowrap;
}
.toast-stack {
  position: fixed;
  right: var(--space-4);
  bottom: var(--space-4);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  z-index: var(--z-toast);
  max-width: 360px;
  pointer-events: none;
}
.toast {
  pointer-events: auto;
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  box-shadow: var(--shadow-md);
  font-size: var(--text-sm);
  color: var(--text-primary);
}
.toast-icon {
  flex-shrink: 0;
}
.toast-text {
  flex: 1;
}
.toast-close {
  border: none;
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 2px;
  border-radius: var(--radius-sm);
}
.toast-close:hover {
  color: var(--text-primary);
  background: var(--bg-surface);
}
.toast-danger {
  border-color: var(--status-danger);
}
.toast-danger .toast-icon {
  color: var(--status-danger);
}
.toast-success {
  border-color: var(--status-online);
}
.toast-success .toast-icon {
  color: var(--status-online);
}
.toast-info .toast-icon {
  color: var(--accent-primary);
}
.toast-slide-enter-active,
.toast-slide-leave-active {
  transition: all var(--transition-base);
}
.toast-slide-enter-from,
.toast-slide-leave-to {
  opacity: 0;
  transform: translateY(8px);
}
</style>
