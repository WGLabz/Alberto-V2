<script setup lang="ts">
import { onMounted, ref } from 'vue';
import ApprovalCard, { type ApprovalItem } from '@/components/base/ApprovalCard.vue';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import BaseCard from '@/components/base/BaseCard.vue';
import BaseInput from '@/components/base/BaseInput.vue';
import { useApi } from '@/composables/useApi';
import { useUiStore } from '@/stores/ui';

interface ScheduleRow {
  id: string;
  title: string;
  schedule_kind: string;
  cron_expr?: string;
  run_at?: string;
  timezone: string;
  status: string;
  prompt_or_message: string;
}

interface ActivityRow {
  id: number;
  event_type?: string;
  summary?: string;
  created_at?: string;
}

const { request } = useApi();
const ui = useUiStore();

const approvals = ref<ApprovalItem[]>([]);
const schedules = ref<ScheduleRow[]>([]);
const activity = ref<ActivityRow[]>([]);
const busyId = ref<string | null>(null);

const title = ref('');
const cronExpr = ref('0 9 * * *');
const message = ref('');

async function loadAll() {
  try {
    const [boot, sch] = await Promise.all([
      request<{ pending_approvals: ApprovalItem[]; delta_events: ActivityRow[] }>('/api/v1/bootstrap'),
      request<{ items: ScheduleRow[] }>('/api/v1/schedules'),
    ]);
    approvals.value = boot.pending_approvals;
    activity.value = boot.delta_events.slice(-20).reverse();
    schedules.value = sch.items;
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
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

async function createSchedule() {
  if (!title.value.trim() || !message.value.trim()) return;
  try {
    await request('/api/v1/schedules', {
      method: 'POST',
      idempotent: true,
      body: JSON.stringify({
        title: title.value.trim(),
        schedule_kind: 'cron',
        cron_expr: cronExpr.value.trim(),
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC',
        action_mode: 'deterministic_notify',
        prompt_or_message: message.value.trim(),
      }),
    });
    title.value = '';
    message.value = '';
    ui.showToast('Schedule created', 'success');
    await loadAll();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function deleteSchedule(id: string) {
  await request(`/api/v1/schedules/${encodeURIComponent(id)}`, { method: 'DELETE' });
  schedules.value = schedules.value.filter((s) => s.id !== id);
  ui.showToast('Schedule deleted', 'info');
}

onMounted(() => void loadAll());
</script>

<template>
  <div class="stack">
    <div class="row-between">
      <div>
        <h2>Approvals, Schedules & Activity</h2>
        <p class="muted">1-click HITL approvals (anti-TOCTOU verified), zero-token cron jobs, and live audit ticker.</p>
      </div>
      <BaseButton size="sm" @click="loadAll">Refresh</BaseButton>
    </div>

    <div class="grid-2">
      <div class="stack">
        <h3>Pending HITL Approvals ({{ approvals.length }})</h3>
        <BaseCard v-if="approvals.length === 0">
          <p class="muted">All clear — no pending human-in-the-loop approvals.</p>
        </BaseCard>
        <ApprovalCard
          v-for="a in approvals"
          :key="a.id"
          :approval="a"
          :busy="busyId === a.id"
          @decide="decide"
        />

        <h3 style="margin-top: 8px">Recent Activity</h3>
        <BaseCard class="stack">
          <div v-if="activity.length === 0" class="muted">No recent audit activity recorded yet.</div>
          <div v-for="ev in activity" :key="ev.id" class="row-between">
            <span class="mono">{{ ev.event_type || 'event' }}</span>
            <span class="muted">{{ ev.summary || ev.created_at }}</span>
          </div>
        </BaseCard>
      </div>

      <div class="stack">
        <h3>Scheduled Jobs ({{ schedules.length }})</h3>
        <BaseCard class="stack">
          <BaseInput v-model="title" label="Title" placeholder="Morning briefing" />
          <BaseInput v-model="cronExpr" label="Cron Expression" placeholder="0 9 * * *" monospace />
          <BaseInput v-model="message" label="Prompt or Notification" placeholder="Summarize today's tasks" />
          <BaseButton variant="primary" size="sm" @click="createSchedule">Add Schedule</BaseButton>
        </BaseCard>

        <BaseCard v-for="s in schedules" :key="s.id" class="stack">
          <div class="row-between">
            <strong>{{ s.title }}</strong>
            <BaseBadge :tone="s.status === 'active' ? 'online' : 'offline'">{{ s.status }}</BaseBadge>
          </div>
          <div class="mono muted">{{ s.cron_expr || s.run_at }} ({{ s.timezone }})</div>
          <p class="muted">{{ s.prompt_or_message }}</p>
          <div class="row">
            <BaseButton variant="danger" size="sm" @click="deleteSchedule(s.id)">Delete</BaseButton>
          </div>
        </BaseCard>
      </div>
    </div>
  </div>
</template>
