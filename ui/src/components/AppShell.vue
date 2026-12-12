<script setup lang="ts">
import { computed, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import {
  Activity,
  Brain,
  CheckSquare,
  Clock,
  LogOut,
  Map,
  Menu,
  Moon,
  QrCode,
  Settings,
  Store,
  Sun,
  Wrench,
} from 'lucide-vue-next';
import BaseBadge from './base/BaseBadge.vue';
import BaseButton from './base/BaseButton.vue';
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

const allNavItems = [
  { name: 'village', path: '/', label: 'HQ & Village', icon: Map, hideForChild: false },
  { name: 'approvals', path: '/approvals', label: 'Approvals', icon: CheckSquare, hideForChild: true },
  { name: 'schedules', path: '/schedules', label: 'Schedules', icon: Clock, hideForChild: false },
  { name: 'observability', path: '/observability', label: 'Observability', icon: Activity, hideForChild: false },
  { name: 'memory', path: '/memory', label: 'Memory', icon: Brain, hideForChild: false },
  { name: 'marketplace', path: '/marketplace', label: 'Marketplace', icon: Store, hideForChild: false },
  { name: 'helpers', path: '/helpers', label: 'Tool Shed', icon: Wrench, hideForChild: false },
];
const navItems = computed(() =>
  allNavItems.filter((item) => !(item.hideForChild && auth.isChild)),
);

const settingsNavItem = { name: 'settings', path: '/settings', label: 'Settings', icon: Settings };

const viewTitle = computed(() => String(route.meta.title ?? 'Alberto v2'));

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
        <BaseBadge v-if="auth.currentUser" tone="neutral" data-testid="user-badge">
          {{ auth.currentUser.display_name }} · {{ auth.currentUser.role }}
        </BaseBadge>

        <BaseBadge :tone="hubConnected ? 'online' : 'offline'">
          {{ hubConnected ? 'Hub Live' : 'Hub Sync' }}
        </BaseBadge>

        <RouterLink v-if="!auth.isChild && (pendingApprovalCount ?? 0) > 0" to="/approvals">
          <BaseBadge tone="approval">{{ pendingApprovalCount }} HITL</BaseBadge>
        </RouterLink>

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
      </RouterLink>

      <RouterLink
        :to="settingsNavItem.path"
        class="nav-item nav-item-bottom"
        :class="{ active: route.name === settingsNavItem.name }"
        :title="settingsNavItem.label"
      >
        <component :is="settingsNavItem.icon" :size="20" class="nav-icon" />
        <span v-if="ui.sidebarExpanded" class="nav-label">{{ settingsNavItem.label }}</span>
      </RouterLink>
    </aside>

    <main class="main-content">
      <slot />
    </main>

    <QrPairModal :open="qrOpen" @close="qrOpen = false" />

    <div v-if="ui.toastMessage" class="toast" :class="`toast-${ui.toastTone}`">
      {{ ui.toastMessage }}
    </div>
  </div>
</template>

<style scoped>
.view-title {
  font-size: var(--text-lg);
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
  color: #1a1408;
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
.nav-item-bottom {
  margin-top: auto;
}
.nav-item.active::before {
  content: '';
  position: absolute;
  left: -8px;
  top: 6px;
  bottom: 6px;
  width: 3px;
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
.toast {
  position: fixed;
  right: var(--space-4);
  bottom: var(--space-4);
  padding: var(--space-2) var(--space-4);
  border-radius: var(--radius-md);
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  box-shadow: var(--shadow-md);
  font-size: var(--text-sm);
  z-index: var(--z-toast);
}
.toast-danger {
  border-color: var(--status-danger);
  color: var(--status-danger);
}
.toast-success {
  border-color: var(--status-online);
  color: var(--status-online);
}
</style>
