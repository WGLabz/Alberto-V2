<script setup lang="ts">
import { ref, watch } from 'vue';
import QRCode from 'qrcode';
import BaseModal from './base/BaseModal.vue';
import BaseButton from './base/BaseButton.vue';
import BaseBadge from './base/BaseBadge.vue';
import { useApi } from '@/composables/useApi';
import { useAuthStore, type SessionInfo, type UserInfo } from '@/stores/auth';

const props = defineProps<{ open: boolean }>();
const emit = defineEmits<{ (e: 'close'): void }>();

const { request } = useApi();
const auth = useAuthStore();
const pairCode = ref<string | null>(null);
const baseUrl = ref<string>('');
const lanVpnHint = ref<string>('');
const expiresAt = ref<string>('');
const qrDataUrl = ref<string | null>(null);
const targetUserId = ref<string>('');
const householdUsers = ref<UserInfo[]>([]);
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

async function loadUsersIfOwner() {
  if (!auth.isOwner) {
    householdUsers.value = [];
    return;
  }
  try {
    const res = await request<{ items: UserInfo[] }>('/api/v1/users');
    householdUsers.value = res.items.filter((u) => u.is_active);
  } catch {
    householdUsers.value = [];
  }
}

async function generateQr() {
  loading.value = true;
  error.value = null;
  try {
    const body =
      auth.isOwner && targetUserId.value
        ? JSON.stringify({ target_user_id: targetUserId.value })
        : undefined;
    const res = await request<{
      pair_code: string;
      base_url: string;
      lan_vpn_hint?: string;
      expires_at: string;
    }>('/api/v1/auth/pair/qr', {
      method: 'POST',
      body,
    });
    pairCode.value = res.pair_code;
    baseUrl.value = res.base_url;
    lanVpnHint.value = res.lan_vpn_hint ?? '';
    expiresAt.value = res.expires_at;
    const payload = JSON.stringify({ base_url: res.base_url, pair_code: res.pair_code });
    qrDataUrl.value = await QRCode.toDataURL(payload, { width: 200, margin: 1 });
  } catch (err) {
    error.value = (err as Error).message;
    qrDataUrl.value = null;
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
      targetUserId.value = auth.currentUser?.id ?? '';
      void loadUsersIfOwner();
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

        <div v-if="auth.isOwner && householdUsers.length > 1" class="row">
          <label class="muted" for="qr-target-user">Pair device for:</label>
          <select
            id="qr-target-user"
            v-model="targetUserId"
            class="user-select"
            data-testid="qr-target-user-select"
            @change="generateQr"
          >
            <option v-for="u in householdUsers" :key="u.id" :value="u.id">
              {{ u.display_name }} (@{{ u.username }} · {{ u.role }})
            </option>
          </select>
        </div>

        <p v-if="error" class="err-text">{{ error }}</p>
        <div v-else-if="pairCode" class="qr-payload mono">
          <img
            v-if="qrDataUrl"
            :src="qrDataUrl"
            alt="Mobile pairing QR code"
            class="qr-img"
            data-testid="qr-code-image"
          />
          <div class="code-big">{{ pairCode }}</div>
          <div class="muted">Hub: {{ baseUrl }}</div>
          <div v-if="lanVpnHint" class="muted">{{ lanVpnHint }}</div>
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
              <BaseBadge v-if="s.user" tone="neutral">{{ s.user.display_name }}</BaseBadge>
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
.qr-payload {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--space-1);
  text-align: center;
}
.qr-img {
  width: 180px;
  height: 180px;
  border-radius: var(--radius-sm);
  background: #ffffff;
  padding: 6px;
}
.user-select {
  height: 30px;
  padding: 0 28px 0 8px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background-color: var(--bg-elevated);
  color: var(--text-primary);
  font-size: var(--text-sm);
}
.code-big {
  font-size: var(--text-base);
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
