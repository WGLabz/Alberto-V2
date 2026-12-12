<script setup lang="ts">
import { onMounted, ref } from 'vue';
import { Clock, Plus, RefreshCw, Trash2 } from 'lucide-vue-next';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import BaseCard from '@/components/base/BaseCard.vue';
import BaseInput from '@/components/base/BaseInput.vue';
import BaseModal from '@/components/base/BaseModal.vue';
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

const { request } = useApi();
const ui = useUiStore();

const schedules = ref<ScheduleRow[]>([]);
const loading = ref(true);
const createOpen = ref(false);
const saving = ref(false);
const deleteTarget = ref<ScheduleRow | null>(null);

const title = ref('');
const cronExpr = ref('0 9 * * *');
const message = ref('');

async function loadSchedules() {
  loading.value = true;
  try {
    const res = await request<{ items: ScheduleRow[] }>('/api/v1/schedules');
    schedules.value = res.items ?? [];
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    loading.value = false;
  }
}

async function createSchedule() {
  if (!title.value.trim() || !message.value.trim()) {
    ui.showToast('Title and prompt/notification are required', 'danger');
    return;
  }
  saving.value = true;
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
    cronExpr.value = '0 9 * * *';
    message.value = '';
    createOpen.value = false;
    ui.showToast('Schedule created', 'success');
    await loadSchedules();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    saving.value = false;
  }
}

async function confirmDelete() {
  if (!deleteTarget.value) return;
  const target = deleteTarget.value;
  try {
    await request(`/api/v1/schedules/${encodeURIComponent(target.id)}`, { method: 'DELETE' });
    schedules.value = schedules.value.filter((s) => s.id !== target.id);
    deleteTarget.value = null;
    ui.showToast('Schedule deleted', 'info');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

onMounted(() => void loadSchedules());
</script>

<template>
  <div class="schedules-page stack">
    <div class="page-header">
      <div>
        <div class="row">
          <h1 class="page-header-title">Schedules</h1>
          <BaseBadge tone="neutral">{{ schedules.length }} Jobs</BaseBadge>
        </div>
        <p class="page-header-sub">
          Recurring zero-token cron triggers and automated agent check-ins.
        </p>
      </div>
      <div class="row">
        <BaseButton size="sm" :loading="loading" @click="loadSchedules">
          <RefreshCw :size="14" />
          Refresh
        </BaseButton>
        <BaseButton variant="primary" size="sm" @click="createOpen = true">
          <Plus :size="14" />
          New Schedule
        </BaseButton>
      </div>
    </div>

    <div v-if="loading && schedules.length === 0" class="grid-auto">
      <div class="skeleton" style="height: 130px" />
      <div class="skeleton" style="height: 130px" />
    </div>

    <BaseCard v-else-if="schedules.length === 0" padding="lg">
      <div class="empty-state">
        <Clock :size="28" />
        <p class="empty-state-title">No scheduled jobs yet</p>
        <p class="muted">Create a recurring cron job or ask Butler to schedule a reminder.</p>
        <BaseButton variant="primary" size="sm" style="margin-top: 8px" @click="createOpen = true">
          <Plus :size="14" />
          Create First Schedule
        </BaseButton>
      </div>
    </BaseCard>

    <div v-else class="grid-auto">
      <BaseCard v-for="s in schedules" :key="s.id" class="schedule-card stack">
        <div class="row-between">
          <strong>{{ s.title }}</strong>
          <BaseBadge :tone="s.status === 'active' ? 'online' : 'offline'">{{ s.status }}</BaseBadge>
        </div>
        <div class="cron-pill mono">
          <Clock :size="13" />
          <span>{{ s.cron_expr || s.run_at }}</span>
          <span class="muted">· {{ s.timezone }}</span>
        </div>
        <p class="muted schedule-msg">{{ s.prompt_or_message }}</p>
        <div class="row-between schedule-footer">
          <span class="mono muted" style="font-size: 11px">{{ s.id }}</span>
          <BaseButton variant="ghost" size="sm" @click="deleteTarget = s">
            <Trash2 :size="14" />
            Delete
          </BaseButton>
        </div>
      </BaseCard>
    </div>

    <BaseModal :open="createOpen" title="New Schedule" @close="createOpen = false">
      <form class="stack" @submit.prevent="createSchedule">
        <BaseInput v-model="title" label="Title" placeholder="Morning briefing" />
        <BaseInput
          v-model="cronExpr"
          label="Cron Expression"
          placeholder="0 9 * * *"
          hint="Standard 5-field cron (minute hour day month weekday)"
          monospace
        />
        <BaseInput
          v-model="message"
          label="Prompt or Notification"
          placeholder="Summarize today's tasks and calendar"
        />
        <div class="row" style="justify-content: flex-end; margin-top: 8px">
          <BaseButton variant="ghost" size="sm" @click="createOpen = false">Cancel</BaseButton>
          <BaseButton variant="primary" size="sm" type="submit" :loading="saving">
            Create Schedule
          </BaseButton>
        </div>
      </form>
    </BaseModal>

    <BaseModal
      :open="Boolean(deleteTarget)"
      title="Delete Schedule"
      destructive
      @close="deleteTarget = null"
    >
      <div class="stack">
        <p>
          Permanently remove <strong>{{ deleteTarget?.title }}</strong>? This cannot be undone.
        </p>
        <div class="row" style="justify-content: flex-end">
          <BaseButton variant="ghost" size="sm" @click="deleteTarget = null">Cancel</BaseButton>
          <BaseButton variant="danger" size="sm" @click="confirmDelete">
            Delete Schedule
          </BaseButton>
        </div>
      </div>
    </BaseModal>
  </div>
</template>

<style scoped>
.schedules-page {
  width: 100%;
  max-width: var(--page-max-width);
  margin: 0 auto;
}
.schedule-card {
  justify-content: space-between;
}
.cron-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--text-xs);
  padding: 4px 8px;
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  width: fit-content;
}
.schedule-msg {
  line-height: 1.45;
  flex: 1;
}
.schedule-footer {
  padding-top: var(--space-2);
  border-top: 1px solid var(--border-subtle);
}
</style>
