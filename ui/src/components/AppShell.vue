<script setup lang="ts">
import { computed, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import {
  Brain,
  CheckSquare,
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
import QrPairModal from './QrPairModal.vue';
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
const qrOpen = ref(false);

const navItems = [
  { name: 'village', path: '/', label: 'HQ & Village', icon: Map },
  { name: 'marketplace', path: '/marketplace', label: 'Marketplace', icon: Store },
  { name: 'approvals', path: '/approvals', label: 'Approvals', icon: CheckSquare },
  { name: 'memory', path: '/memory', label: 'Memory', icon: Brain },
  { name: 'helpers', path: '/helpers', label: 'Tool Shed', icon: Wrench },
];

const settingsNavItem = { name: 'settings', path: '/settings', label: 'Settings', icon: Settings };

const viewTitle = computed(() => String(route.meta.title ?? 'Alberto v2'));

function handleLogout() {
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
        <strong class="view-title">{{ viewTitle }}</strong>
      </div>

      <div class="row">
        <BaseBadge v-if="auth.currentUser" tone="neutral" data-testid="user-badge">
          {{ auth.currentUser.display_name }} · {{ auth.currentUser.role }}
        </BaseBadge>

        <BaseBadge :tone="hubConnected ? 'online' : 'offline'">
          {{ hubConnected ? 'Hub Live' : 'Hub Sync' }}
        </BaseBadge>

        <RouterLink v-if="(pendingApprovalCount ?? 0) > 0" to="/approvals">
          <BaseBadge tone="approval">{{ pendingApprovalCount }} HITL</BaseBadge>
        </RouterLink>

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
  font-size: var(--text-base);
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
  background: var(--bg-elevated);
  color: var(--accent-primary);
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
