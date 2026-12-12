<script setup lang="ts">
import { onMounted, ref } from 'vue';
import { RefreshCw, ShieldCheck } from 'lucide-vue-next';
import ApprovalCard, { type ApprovalItem } from '@/components/base/ApprovalCard.vue';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import BaseCard from '@/components/base/BaseCard.vue';
import { useApi } from '@/composables/useApi';
import { useUiStore } from '@/stores/ui';

const { request } = useApi();
const ui = useUiStore();

const approvals = ref<ApprovalItem[]>([]);
const loading = ref(true);
const busyId = ref<string | null>(null);

async function loadApprovals() {
  loading.value = true;
  try {
    const boot = await request<{ pending_approvals: ApprovalItem[] }>('/api/v1/bootstrap');
    approvals.value = boot.pending_approvals ?? [];
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    loading.value = false;
  }
}

async function decide(payload: { id: string; decision: 'approved' | 'denied'; tool_args_hash: string }) {
  busyId.value = payload.id;
  try {
    await request(`/api/v1/approvals/${encodeURIComponent(payload.id)}/resolve`, {
      method: 'POST',
      idempotent: true,
      body: JSON.stringify({
        decision: payload.decision,
        tool_args_hash: payload.tool_args_hash,
      }),
    });
    approvals.value = approvals.value.filter((a) => a.id !== payload.id);
    ui.showToast(`Approval ${payload.decision}`, 'success');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    busyId.value = null;
  }
}

onMounted(() => void loadApprovals());
</script>

<template>
  <div class="approvals-page stack">
    <div class="page-header">
      <div>
        <div class="row">
          <h1 class="page-header-title">Approvals</h1>
          <BaseBadge :tone="approvals.length > 0 ? 'approval' : 'online'">
            {{ approvals.length }} Pending
          </BaseBadge>
        </div>
        <p class="page-header-sub">
          Human-in-the-loop review for high-risk tool executions (anti-TOCTOU verified).
        </p>
      </div>
      <BaseButton size="sm" :loading="loading" @click="loadApprovals">
        <RefreshCw :size="14" />
        Refresh
      </BaseButton>
    </div>

    <div v-if="loading && approvals.length === 0" class="stack">
      <div class="skeleton" style="height: 110px" />
      <div class="skeleton" style="height: 110px" />
    </div>

    <BaseCard v-else-if="approvals.length === 0" padding="lg">
      <div class="empty-state">
        <ShieldCheck :size="28" style="color: var(--status-online)" />
        <p class="empty-state-title">Inbox clear</p>
        <p class="muted">No agents are waiting on high-risk tool approval right now.</p>
      </div>
    </BaseCard>

    <div v-else class="approval-list stack">
      <ApprovalCard
        v-for="a in approvals"
        :key="a.id"
        :approval="a"
        :busy="busyId === a.id"
        @decide="decide"
      />
    </div>
  </div>
</template>

<style scoped>
.approvals-page {
  width: 100%;
  max-width: var(--page-max-width);
  margin: 0 auto;
}
.approval-list {
  gap: var(--space-3);
}
</style>
