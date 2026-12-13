<script setup lang="ts">
import { onMounted, onUnmounted, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import AppShell from '@/components/AppShell.vue';
import { decodeJwtExpMs, isTokenExpiringSoon, useAuthStore } from '@/stores/auth';
import { useNotificationsStore } from '@/stores/notifications';
import { PROACTIVE_REFRESH_SKEW_MS, useApi } from '@/composables/useApi';
import { useVillageWs } from '@/composables/useVillageWs';

const route = useRoute();
const router = useRouter();
const auth = useAuthStore();
const notifications = useNotificationsStore();
const { tryRefresh } = useApi();
const ws = useVillageWs();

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
  }
  document.addEventListener('visibilitychange', refreshIfReturningStale);
  window.addEventListener('focus', refreshIfReturningStale);
});

onUnmounted(() => {
  clearRefreshTimer();
  document.removeEventListener('visibilitychange', refreshIfReturningStale);
  window.removeEventListener('focus', refreshIfReturningStale);
});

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
    } else {
      clearRefreshTimer();
      ws.disconnect();
      if (!route.meta.public && !route.meta.embed) {
        void router.replace({ name: 'login' });
      }
    }
  },
);

watch(
  () => ws.events.value[0],
  (ev) => {
    if (!ev) return;
    if (ev.type === 'approval.requested' || ev.type === 'approval.created') {
      notifications.push({
        id: `ev-${ev.event_id}`,
        kind: 'action',
        title: 'HITL Approval Needed',
        body: `${String(ev.data.agent_id ?? 'Agent')} requested ${String(ev.data.tool_name ?? 'a high-risk tool')}.`,
        createdAt: ev.ts,
        route: '/approvals',
      });
    } else if (ev.type === 'agent.alert' || ev.type.endsWith('.failed')) {
      notifications.push({
        id: `ev-${ev.event_id}`,
        kind: 'alert',
        title: String(ev.data.title ?? ev.type),
        body: String(ev.data.message ?? ev.data.error ?? 'An agent alert occurred.'),
        createdAt: ev.ts,
        route: '/observability',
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
