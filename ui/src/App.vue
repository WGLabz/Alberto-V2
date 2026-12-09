<script setup lang="ts">
import { onMounted, watch } from 'vue';
import { useRoute } from 'vue-router';
import AppShell from '@/components/AppShell.vue';
import { useAuthStore } from '@/stores/auth';
import { useVillageWs } from '@/composables/useVillageWs';

const route = useRoute();
const auth = useAuthStore();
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
