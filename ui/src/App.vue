<script setup lang="ts">
import { onMounted, onUnmounted, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import AppShell from '@/components/AppShell.vue';
import { decodeJwtExpMs, isTokenExpiringSoon, useAuthStore } from '@/stores/auth';
import { useNotificationsStore } from '@/stores/notifications';
import { useUiStore } from '@/stores/ui';
import { PROACTIVE_REFRESH_SKEW_MS, useApi } from '@/composables/useApi';
import { useNotificationsWs } from '@/composables/useNotificationsWs';
import { useVillageWs } from '@/composables/useVillageWs';

const route = useRoute();
const router = useRouter();
const auth = useAuthStore();
const notifications = useNotificationsStore();
const ui = useUiStore();
const { request, tryRefresh } = useApi();
const ws = useVillageWs();
const notifWs = useNotificationsWs();

async function hydrateAttentionCount() {
  if (!auth.isAuthenticated) return;
  try {
    const res = await request<{ unread_count: number }>('/api/v1/attention?status=unread&limit=1');
    ui.setUnreadAttentionCount(res.unread_count ?? 0);
  } catch {
    // Non-fatal
  }
}

let refreshTimer: ReturnType<typeof setTimeout> | null = null;

function clearRefreshTimer() {
  if (refreshTimer) {
    clearTimeout(refreshTimer);
    refreshTimer = null;
  }
}

function scheduleProactiveRefresh(token: string | null) {
  clearRefreshTimer();
  if (!token || !auth.refreshToken) return;
  const expMs = decodeJwtExpMs(token);
  if (expMs === null) return;
  const delayMs = Math.max(0, expMs - Date.now() - PROACTIVE_REFRESH_SKEW_MS);
  refreshTimer = setTimeout(() => {
    refreshTimer = null;
    if (auth.isAuthenticated && auth.refreshToken) {
      void tryRefresh();
    }
  }, delayMs);
}

function refreshIfReturningStale() {
  if (document.visibilityState !== 'visible') return;
  auth.syncFromStorage();
  if (
    auth.isAuthenticated &&
    auth.refreshToken &&
    isTokenExpiringSoon(auth.accessToken, PROACTIVE_REFRESH_SKEW_MS)
  ) {
    void tryRefresh();
  }
}

onMounted(() => {
  if (auth.isAuthenticated) {
    scheduleProactiveRefresh(auth.accessToken);
    void ws.connect();
    void notifWs.connect();
    void hydrateAttentionCount();
  }
  document.addEventListener('visibilitychange', refreshIfReturningStale);
  window.addEventListener('focus', refreshIfReturningStale);
});

onUnmounted(() => {
  clearRefreshTimer();
  notifWs.disconnect();
  document.removeEventListener('visibilitychange', refreshIfReturningStale);
  window.removeEventListener('focus', refreshIfReturningStale);
});

watch(
  () => notifWs.unreadDelta.value,
  () => {
    void hydrateAttentionCount();
  },
);

watch(
  () => auth.accessToken,
  (token) => {
    scheduleProactiveRefresh(token);
  },
);

watch(
  () => auth.isAuthenticated,
  (loggedIn) => {
    if (loggedIn) {
      scheduleProactiveRefresh(auth.accessToken);
      void ws.connect();
      void notifWs.connect();
      void hydrateAttentionCount();
    } else {
      clearRefreshTimer();
      notifWs.disconnect();
      ws.disconnect();
      if (!route.meta.public && !route.meta.embed) {
        void router.replace({ name: 'login' });
      }
    }
  },
);

watch(
  () => ws.pendingApprovals.value.length,
  (count) => {
    if (count === 0) {
      notifications.markApprovalsRead();
    }
  },
);

watch(
  () => ws.events.value[0],
  (ev) => {
    if (!ev) return;
    if (ev.type === 'approval.resolved') {
      if (ws.pendingApprovals.value.length === 0) {
        notifications.markApprovalsRead();
      }
    } else if (ev.type === 'attention.created') {
      if (typeof ev.data.unread_count === 'number') {
        ui.setUnreadAttentionCount(ev.data.unread_count);
      } else {
        ui.setUnreadAttentionCount(ui.unreadAttentionCount + 1);
      }
      notifications.push({
        id: `att-${ev.data.id ?? ev.event_id}`,
        kind: 'alert',
        title: String(ev.data.title ?? 'New Briefing'),
        body: String(ev.data.summary ?? 'Open Attention Hub to view details.'),
        createdAt: ev.ts,
        route: '/attention',
      });
    } else if (ev.type === 'agent.alert' || ev.type.endsWith('.failed')) {
      notifications.push({
        id: `ev-${ev.event_id}`,
        kind: 'alert',
        title: String(ev.data.title ?? ev.type),
        body: String(ev.data.summary ?? ev.data.message ?? ev.data.error ?? 'An agent alert occurred.'),
        createdAt: ev.ts,
        route: '/attention',
      });
    } else if (ev.type === 'schedule.triggered' || ev.type === 'memory.graph_updated') {
      notifications.push({
        id: `ev-${ev.event_id}`,
        kind: 'update',
        title: ev.type === 'schedule.triggered' ? 'Schedule Executed' : 'Memory Graph Updated',
        body: String(ev.data.summary ?? ev.data.job_id ?? 'Background update completed.'),
        createdAt: ev.ts,
        route: ev.type === 'schedule.triggered' ? '/schedules' : '/memory',
      });
    }
  },
);
</script>

<template>
  <RouterView v-if="route.meta.public || route.meta.embed" />
  <AppShell
    v-else
    :hub-connected="ws.connected.value"
    :pending-approval-count="ws.pendingApprovals.value.length"
  >
    <RouterView />
  </AppShell>
</template>
