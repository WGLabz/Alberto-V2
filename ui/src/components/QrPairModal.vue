<script setup lang="ts">
import { ref, watch } from 'vue';
import BaseModal from './base/BaseModal.vue';
import BaseButton from './base/BaseButton.vue';
import BaseBadge from './base/BaseBadge.vue';
import { useApi } from '@/composables/useApi';
import type { SessionInfo } from '@/stores/auth';

const props = defineProps<{ open: boolean }>();
const emit = defineEmits<{ (e: 'close'): void }>();

const { request } = useApi();
const pairCode = ref<string | null>(null);
const baseUrl = ref<string>('');
const expiresAt = ref<string>('');
const sessions = ref<SessionInfo[]>([]);
const loading = ref(false);
const error = ref<string | null>(null);

async function loadSessions() {
  try {
    const res = await request<{ items: SessionInfo[] }>('/api/v1/auth/sessions');
    sessions.value = res.items;
  } catch {
    sessions.value = [];
  }
}

async function generateQr() {
  loading.value = true;
  error.value = null;
  try {
    const res = await request<{ pair_code: string; base_url: string; expires_at: string }>(
      '/api/v1/auth/pair/qr',
      { method: 'POST' },
    );
    pairCode.value = res.pair_code;
    baseUrl.value = res.base_url;
    expiresAt.value = res.expires_at;
  } catch (err) {
    error.value = (err as Error).message;
  } finally {
    loading.value = false;
  }
}

async function revoke(sessionId: string) {
  await request(`/api/v1/auth/sessions/${encodeURIComponent(sessionId)}`, { method: 'DELETE' });
  sessions.value = sessions.value.filter((s) => s.id !== sessionId);
}

watch(
  () => props.open,
  (isOpen) => {
    if (isOpen) {
      void generateQr();
      void loadSessions();
    }
  },
);
</script>

<template>
  <BaseModal :open="open" title="Pair Mobile & Active Devices" @close="emit('close')">
    <div class="stack">
      <div class="qr-box">
        <div class="row-between">
          <strong>1-Scan Mobile Pair Code (60s TTL)</strong>
          <BaseButton size="sm" :loading="loading" @click="generateQr">Regenerate</BaseButton>
        </div>
        <p v-if="error" class="err-text">{{ error }}</p>
        <div v-else-if="pairCode" class="qr-payload mono">
          <div class="code-big">{{ pairCode }}</div>
          <div class="muted">Hub: {{ baseUrl }}</div>
          <div class="muted">Expires: {{ expiresAt }}</div>
        </div>
      </div>

      <div class="stack">
        <strong>Active Client Sessions ({{ sessions.length }})</strong>
        <div v-if="sessions.length === 0" class="muted">No active device sessions.</div>
        <div v-for="s in sessions" :key="s.id" class="sess-row row-between">
          <div>
            <div class="row">
              <strong>{{ s.device_name }}</strong>
              <BaseBadge tone="online">{{ s.platform }}</BaseBadge>
            </div>
            <div class="muted mono">{{ s.id }}</div>
          </div>
          <BaseButton variant="danger" size="sm" @click="revoke(s.id)">Revoke</BaseButton>
        </div>
      </div>
    </div>
  </BaseModal>
</template>

<style scoped>
.qr-box {
  padding: var(--space-3);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg-canvas);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
.code-big {
  font-size: var(--text-lg);
  font-weight: 600;
  color: var(--accent-primary);
  word-break: break-all;
}
.sess-row {
  padding: var(--space-2);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
}
.err-text {
  color: var(--status-danger);
  font-size: var(--text-sm);
}
</style>
