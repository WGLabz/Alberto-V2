<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { Clock, RefreshCw, ShieldCheck } from 'lucide-vue-next';
import ApprovalCard, { type ApprovalItem } from '@/components/base/ApprovalCard.vue';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import BaseCard from '@/components/base/BaseCard.vue';
import { useApi } from '@/composables/useApi';
import { useVillageWs } from '@/composables/useVillageWs';
import { useUiStore } from '@/stores/ui';

interface ApprovalHistoryRow extends ApprovalItem {
  decided_by?: string | null;
  decided_at?: string | null;
  resolved_at?: string | null;
  created_at?: string | null;
}

const { request } = useApi();
const ws = useVillageWs();
const ui = useUiStore();

const allApprovals = ref<ApprovalHistoryRow[]>([]);
const activeTab = ref<'pending' | 'history'>('pending');
const loading = ref(true);
const busyId = ref<string | null>(null);

function effectiveStatus(row: ApprovalHistoryRow): string {
  const st = row.status || 'pending';
  if (st === 'pending' && row.expires_at) {
    const exp = Date.parse(row.expires_at);
    if (!Number.isNaN(exp) && exp <= Date.now()) {
      return 'expired';
    }
  }
  return st;
}

const pendingApprovals = computed(() =>
  allApprovals.value.filter((a) => effectiveStatus(a) === 'pending'),
);
const historyApprovals = computed(() =>
  allApprovals.value
    .filter((a) => effectiveStatus(a) !== 'pending')
    .map((a) => ({ ...a, status: effectiveStatus(a) })),
);

function historyTone(status?: string): 'online' | 'danger' | 'offline' | 'neutral' {
  if (status === 'approved') return 'online';
  if (status === 'denied') return 'danger';
  if (status === 'expired') return 'offline';
  return 'neutral';
}

function historyStatusLabel(status?: string): string {
  if (status === 'approved') return 'Approved';
  if (status === 'denied') return 'Denied';
  if (status === 'expired') return 'Expired';
  if (status === 'schema_changed') return 'Invalidated';
  return status || 'Unknown';
}

function humanizeToolName(raw: string): string {
  const stripped = raw.replace(/^mcp__[^_]+__/i, '').replace(/^[a-z0-9-]+[:./]/i, '');
  const words = stripped
    .replace(/([a-z])([A-Z])/g, '$1 $2')
    .replace(/[_-]+/g, ' ')
    .trim();
  if (!words) return raw;
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function summarizeArgs(row: ApprovalHistoryRow): string {
  try {
    const obj = JSON.parse(row.tool_args_json || '{}');
    if (!obj || typeof obj !== 'object' || Array.isArray(obj)) return '';
    return Object.entries(obj as Record<string, unknown>)
      .filter(([, v]) => v !== null && v !== undefined && String(v).trim() !== '')
      .slice(0, 3)
      .map(([k, v]) => {
        const val = typeof v === 'object' ? JSON.stringify(v) : String(v);
        const cleanVal = val.length > 60 ? `${val.slice(0, 57)}…` : val;
        return `${k.replace(/[_-]+/g, ' ')}: ${cleanVal}`;
      })
      .join(' · ');
  } catch {
    return '';
  }
}

function formatArgs(row: ApprovalHistoryRow): string {
  try {
    return JSON.stringify(JSON.parse(row.tool_args_json || '{}'), null, 2);
  } catch {
    return row.tool_args_json || '{}';
  }
}

function formatWhen(iso?: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString();
}

function formatDecidedBy(decidedBy?: string | null): string {
  if (!decidedBy) return '';
  return decidedBy.split(':')[0] || decidedBy;
}

async function loadApprovals() {
  loading.value = true;
  try {
    const res = await request<{ items: ApprovalHistoryRow[] }>('/api/v1/approvals');
    allApprovals.value = res.items ?? [];
    ws.syncPendingApprovals(pendingApprovals.value);
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    loading.value = false;
  }
}

async function decide(payload: { id: string; decision: 'approved' | 'denied'; tool_args_hash: string }) {
  busyId.value = payload.id;
  try {
    const res = await request<{ resume_error?: string }>(
      `/api/v1/approvals/${encodeURIComponent(payload.id)}/resolve`,
      {
        method: 'POST',
        idempotent: true,
        body: JSON.stringify({
          decision: payload.decision,
          tool_args_hash: payload.tool_args_hash,
        }),
      },
    );
    if (res.resume_error) {
      ui.showToast(`Approval ${payload.decision}, but resume failed: ${res.resume_error}`, 'danger');
    } else {
      ui.showToast(`Approval ${payload.decision}`, 'success');
    }
    await loadApprovals();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    busyId.value = null;
  }
}

onMounted(() => void loadApprovals());
</script>

<template>
  <div class="approvals-page page-container stack">
    <div class="page-header">
      <div>
        <div class="row">
          <h1 class="page-header-title">Approvals</h1>
          <BaseBadge :tone="pendingApprovals.length > 0 ? 'approval' : 'online'">
            {{ pendingApprovals.length }} Pending
          </BaseBadge>
        </div>
        <p class="page-header-sub">
          Review and confirm sensitive actions before your agents execute them.
        </p>
      </div>
      <div class="row">
        <div class="segmented" role="tablist">
          <button
            type="button"
            class="segmented-btn"
            :class="{ active: activeTab === 'pending' }"
            @click="activeTab = 'pending'"
          >
            Pending ({{ pendingApprovals.length }})
          </button>
          <button
            type="button"
            class="segmented-btn"
            :class="{ active: activeTab === 'history' }"
            @click="activeTab = 'history'"
          >
            History ({{ historyApprovals.length }})
          </button>
        </div>
        <BaseButton size="sm" :loading="loading" @click="loadApprovals">
          <RefreshCw :size="14" />
          Refresh
        </BaseButton>
      </div>
    </div>

    <div v-if="loading && allApprovals.length === 0" class="stack">
      <div class="skeleton" style="height: 110px" />
      <div class="skeleton" style="height: 110px" />
    </div>

    <!-- Pending Tab -->
    <template v-else-if="activeTab === 'pending'">
      <BaseCard v-if="pendingApprovals.length === 0" padding="lg">
        <div class="empty-state">
          <ShieldCheck :size="28" style="color: var(--status-online)" />
          <p class="empty-state-title">All clear</p>
          <p class="muted">No agents are waiting for your approval right now.</p>
        </div>
      </BaseCard>

      <div v-else class="approval-list stack">
        <ApprovalCard
          v-for="a in pendingApprovals"
          :key="a.id"
          :approval="a"
          :busy="busyId === a.id"
          @decide="decide"
        />
      </div>
    </template>

    <!-- History Tab -->
    <template v-else>
      <BaseCard v-if="historyApprovals.length === 0" padding="md">
        <div class="empty-state">
          <Clock :size="26" class="muted" />
          <p class="empty-state-title">No approval history yet</p>
          <p class="muted">Approved, denied, and expired requests will appear here.</p>
        </div>
      </BaseCard>

      <div v-else class="approval-list stack">
        <BaseCard v-for="h in historyApprovals" :key="h.id" padding="md">
          <div class="row-between hist-head">
            <div class="row-wrap">
              <BaseBadge :tone="historyTone(h.status)">{{ historyStatusLabel(h.status) }}</BaseBadge>
              <strong class="hist-title">
                {{ h.agent_name || h.agent_id }} — {{ humanizeToolName(h.tool_name) }}
              </strong>
            </div>
            <div class="muted text-2xs">
              <template v-if="h.status === 'expired'">
                Expired {{ formatWhen(h.resolved_at || h.expires_at || h.created_at) }}
              </template>
              <template v-else>
                <template v-if="h.decided_by">{{ formatDecidedBy(h.decided_by) }} · </template>
                {{ formatWhen(h.resolved_at || h.decided_at || h.created_at) }}
              </template>
            </div>
          </div>
          <p v-if="h.reason" class="muted hist-reason">{{ h.reason }}</p>
          <p v-if="summarizeArgs(h)" class="muted hist-summary">{{ summarizeArgs(h) }}</p>
          <details class="hist-args">
            <summary class="muted text-xs hist-toggle">
              Technical details ({{ h.tool_name }})
            </summary>
            <pre class="mono hist-pre">{{ formatArgs(h) }}</pre>
          </details>
        </BaseCard>
      </div>
    </template>
  </div>
</template>

<style scoped>
.approvals-page {
  width: 100%;
  margin: 0 auto;
}
.hist-head {
  gap: var(--space-3);
  flex-wrap: wrap;
}
.hist-title {
  font-size: var(--text-sm);
}
.hist-toggle {
  cursor: pointer;
}
.approval-list {
  gap: var(--space-3);
}
.hist-reason {
  margin: 6px 0 0;
  font-size: 12.5px;
}
.hist-summary {
  margin: 4px 0 0;
  font-size: 12px;
}
.hist-args {
  margin-top: 8px;
}
.hist-pre {
  margin: 6px 0 0;
  padding: 8px 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-input);
  font-size: 11px;
  overflow-x: auto;
}
</style>
