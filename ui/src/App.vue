<script setup lang="ts">
import { onMounted, watch } from 'vue';
import { useRoute } from 'vue-router';
import AppShell from '@/components/AppShell.vue';
import { useAuthStore } from '@/stores/auth';
import { useNotificationsStore } from '@/stores/notifications';
import { useVillageWs } from '@/composables/useVillageWs';

const route = useRoute();
const auth = useAuthStore();
const notifications = useNotificationsStore();
const ws = useVillageWs();

onMounted(() => {
  if (auth.isAuthenticated) void ws.connect();
});

watch(
  () => auth.isAuthenticated,
  (loggedIn) => {
    if (loggedIn) void ws.connect();
    else ws.disconnect();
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
