<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue';
import {
  AlarmClock,
  Clock,
  Flag,
  Pause,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Timer,
  Trash2,
} from 'lucide-vue-next';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import BaseCard from '@/components/base/BaseCard.vue';
import BaseInput from '@/components/base/BaseInput.vue';
import BaseModal from '@/components/base/BaseModal.vue';
import { useApi } from '@/composables/useApi';
import { useUiStore } from '@/stores/ui';

interface ClockRow {
  id: string;
  kind: 'alarm' | 'timer' | 'reminder';
  title: string;
  spoken_message: string;
  schedule_kind: 'once' | 'cron';
  cron_expr?: string | null;
  run_at?: string | null;
  next_run_at?: string | null;
  timezone: string;
  status: string;
}

const { request } = useApi();
const ui = useUiStore();

const activeTab = ref<'reminders' | 'alarms' | 'stopwatch' | 'goals'>('reminders');

interface GoalChecklistItem {
  id: string;
  text: string;
  done: boolean;
}

interface GoalRow {
  id: string;
  title: string;
  status: 'active' | 'paused' | 'completed' | 'archived';
  notes_md: string;
  checklist: GoalChecklistItem[];
  done_count: number;
  total_count: number;
  target_date?: string | null;
}

const goals = ref<GoalRow[]>([]);
const loadingGoals = ref(false);
const newGoalTitle = ref('');
const newGoalTargetDate = ref('');
const newGoalChecklistText = ref('');
const savingGoal = ref(false);

async function loadGoals() {
  loadingGoals.value = true;
  try {
    const res = await request<{ items: GoalRow[] }>('/api/v1/goals');
    goals.value = res.items ?? [];
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    loadingGoals.value = false;
  }
}

async function createGoalQuick() {
  const title = newGoalTitle.value.trim();
  if (!title) return;
  savingGoal.value = true;
  const checklist = newGoalChecklistText.value
    .split('\n')
    .map((ln) => ln.trim())
    .filter(Boolean)
    .map((text) => ({ text, done: false }));
  try {
    await request('/api/v1/goals', {
      method: 'POST',
      body: JSON.stringify({
        title,
        target_date: newGoalTargetDate.value.trim() || null,
        checklist,
      }),
    });
    newGoalTitle.value = '';
    newGoalTargetDate.value = '';
    newGoalChecklistText.value = '';
    await loadGoals();
    ui.showToast('Goal created', 'success');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    savingGoal.value = false;
  }
}

async function toggleGoalChecklistItem(goal: GoalRow, itemId: string) {
  const updatedChecklist = goal.checklist.map((c) =>
    c.id === itemId ? { ...c, done: !c.done } : c,
  );
  try {
    await request(`/api/v1/goals/${encodeURIComponent(goal.id)}`, {
      method: 'PATCH',
      body: JSON.stringify({ checklist: updatedChecklist }),
    });
    await loadGoals();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function setGoalStatus(goal: GoalRow, status: GoalRow['status']) {
  try {
    await request(`/api/v1/goals/${encodeURIComponent(goal.id)}`, {
      method: 'PATCH',
      body: JSON.stringify({ status }),
    });
    await loadGoals();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function deleteGoalItem(goal: GoalRow) {
  try {
    await request(`/api/v1/goals/${encodeURIComponent(goal.id)}`, { method: 'DELETE' });
    await loadGoals();
    ui.showToast('Goal deleted', 'success');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

const schedules = ref<ClockRow[]>([]);
const loadingSchedules = ref(true);
const savingSchedule = ref(false);
const createScheduleOpen = ref(false);
const deleteScheduleTarget = ref<ClockRow | null>(null);

const schedMode = ref<'timer' | 'once' | 'cron'>('timer');
const schedTitle = ref('');
const schedDurationMins = ref<number>(10);
const schedRunAtLocal = ref('');
const schedCron = ref('0 9 * * *');
const schedMessage = ref('');
const nowTickMs = ref(Date.now());
let countdownTimer: ReturnType<typeof setInterval> | null = null;

const cronPresets = [
  { label: 'Hourly', expr: '0 * * * *' },
  { label: 'Morning (8am)', expr: '0 8 * * *' },
  { label: 'Nightly (9pm)', expr: '0 21 * * *' },
  { label: 'Weekly (Mon 9am)', expr: '0 9 * * 1' },
];

const reminderJobs = computed(() =>
  schedules.value.filter((s) => s.kind !== 'alarm'),
);
const alarmJobs = computed(() =>
  schedules.value.filter((s) => s.kind === 'alarm'),
);

async function loadSchedules() {
  loadingSchedules.value = true;
  try {
    const res = await request<{ items: ClockRow[] }>('/api/v1/clock');
    schedules.value = res.items ?? [];
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    loadingSchedules.value = false;
  }
}

function formatCountdown(iso?: string | null): string {
  if (!iso) return '';
  const diffSec = Math.floor((new Date(iso).getTime() - nowTickMs.value) / 1000);
  if (diffSec <= 0) return 'due now';
  const hrs = Math.floor(diffSec / 3600);
  const mins = Math.floor((diffSec % 3600) / 60);
  const secs = diffSec % 60;
  if (hrs > 0) return `${hrs}h ${mins}m ${secs}s`;
  if (mins > 0) return `${mins}m ${secs}s`;
  return `${secs}s`;
}

async function quickStartTimer(label: string, minutes: number) {
  savingSchedule.value = true;
  try {
    await request('/api/v1/clock', {
      method: 'POST',
      idempotent: true,
      body: JSON.stringify({
        kind: 'timer',
        title: `${label} Timer`,
        spoken_message: `${label} timer finished.`,
        schedule_kind: 'once',
        delay_seconds: Math.max(1, Math.round(minutes * 60)),
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC',
      }),
    });
    ui.showToast(`Timer started (${minutes}m)`, 'success');
    await loadSchedules();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    savingSchedule.value = false;
  }
}

async function snoozeSchedule(s: ClockRow, delaySeconds = 300) {
  try {
    await request(`/api/v1/clock/${encodeURIComponent(s.id)}`, {
      method: 'PATCH',
      body: JSON.stringify({ delay_seconds: delaySeconds, status: 'active' }),
    });
    ui.showToast(`Snoozed "${s.title}" by ${Math.round(delaySeconds / 60)}m`, 'info');
    await loadSchedules();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function toggleSchedulePause(s: ClockRow) {
  const nextStatus = s.status === 'active' ? 'paused' : 'active';
  try {
    await request(`/api/v1/clock/${encodeURIComponent(s.id)}`, {
      method: 'PATCH',
      body: JSON.stringify({ status: nextStatus }),
    });
    await loadSchedules();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function createSchedule() {
  const title = schedTitle.value.trim();
  const msg = schedMessage.value.trim() || title;
  if (!title) {
    ui.showToast('Title is required', 'danger');
    return;
  }
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  const payload: Record<string, unknown> = {
    kind: schedMode.value === 'timer' ? 'timer' : 'reminder',
    title,
    spoken_message: msg,
    schedule_kind: schedMode.value === 'cron' ? 'cron' : 'once',
    timezone: tz,
  };
  if (schedMode.value === 'timer') {
    payload.delay_seconds = Math.max(1, Math.round(Number(schedDurationMins.value || 5) * 60));
  } else if (schedMode.value === 'once') {
    if (!schedRunAtLocal.value) {
      ui.showToast('Pick a date and time for the reminder', 'danger');
      return;
    }
    payload.run_at = new Date(schedRunAtLocal.value).toISOString();
  } else {
    payload.cron_expr = schedCron.value.trim();
  }

  savingSchedule.value = true;
  try {
    await request('/api/v1/clock', {
      method: 'POST',
      idempotent: true,
      body: JSON.stringify(payload),
    });
    schedTitle.value = '';
    schedCron.value = '0 9 * * *';
    schedRunAtLocal.value = '';
    schedMessage.value = '';
    createScheduleOpen.value = false;
    ui.showToast(schedMode.value === 'timer' ? 'Timer started' : 'Reminder created', 'success');
    await loadSchedules();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    savingSchedule.value = false;
  }
}

async function confirmDeleteSchedule() {
  if (!deleteScheduleTarget.value) return;
  const target = deleteScheduleTarget.value;
  try {
    await request(`/api/v1/clock/${encodeURIComponent(target.id)}`, { method: 'DELETE' });
    schedules.value = schedules.value.filter((s) => s.id !== target.id);
    deleteScheduleTarget.value = null;
    ui.showToast('Deleted', 'info');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

// --- Alarms ---
const createAlarmOpen = ref(false);
const alarmTime = ref('07:00');
const alarmLabel = ref('Wake up');
const alarmSpokenMsg = ref('');
const alarmDays = ref<number[]>([1, 2, 3, 4, 5]);
const alarmDayDefs = [
  { num: 1, short: 'M', label: 'Mon' },
  { num: 2, short: 'T', label: 'Tue' },
  { num: 3, short: 'W', label: 'Wed' },
  { num: 4, short: 'T', label: 'Thu' },
  { num: 5, short: 'F', label: 'Fri' },
  { num: 6, short: 'S', label: 'Sat' },
  { num: 0, short: 'S', label: 'Sun' },
];

function toggleAlarmDay(day: number) {
  if (alarmDays.value.includes(day)) {
    alarmDays.value = alarmDays.value.filter((d) => d !== day);
  } else {
    alarmDays.value = [...alarmDays.value, day];
  }
}

function formatAlarmTime(s: ClockRow): string {
  if (s.schedule_kind === 'cron' && s.cron_expr) {
    const parts = s.cron_expr.trim().split(/\s+/);
    if (parts.length >= 2) {
      const m = Number(parts[0]);
      const h = Number(parts[1]);
      if (!Number.isNaN(h) && !Number.isNaN(m)) {
        return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}`;
      }
    }
  }
  const iso = s.next_run_at || s.run_at;
  if (iso) {
    const dt = new Date(iso);
    if (!Number.isNaN(dt.getTime())) {
      return `${String(dt.getHours()).padStart(2, '0')}:${String(dt.getMinutes()).padStart(2, '0')}`;
    }
  }
  return '--:--';
}

function formatAlarmRepeat(s: ClockRow): string {
  if (s.schedule_kind !== 'cron' || !s.cron_expr) return 'One-time';
  const parts = s.cron_expr.trim().split(/\s+/);
  const dow = parts[4] || '*';
  if (dow === '*') return 'Every day';
  if (dow === '1-5' || dow === '1,2,3,4,5') return 'Weekdays';
  if (dow === '0,6' || dow === '6,0') return 'Weekends';
  const names = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  return dow
    .split(',')
    .map((d) => names[Number(d)] || d)
    .join(', ');
}

async function createAlarm() {
  const [hhStr, mmStr] = (alarmTime.value || '07:00').split(':');
  const hh = Number(hhStr);
  const mm = Number(mmStr);
  if (Number.isNaN(hh) || Number.isNaN(mm)) {
    ui.showToast('Pick a valid alarm time', 'danger');
    return;
  }
  const cleanLabel = alarmLabel.value.trim() || 'Alarm';
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  const spoken = alarmSpokenMsg.value.trim();
  const payload: Record<string, unknown> = {
    kind: 'alarm',
    title: cleanLabel,
    spoken_message:
      spoken || `${cleanLabel} (${String(hh).padStart(2, '0')}:${String(mm).padStart(2, '0')})`,
    timezone: tz,
  };
  if (alarmDays.value.length > 0) {
    const dow =
      alarmDays.value.length === 7 ? '*' : [...alarmDays.value].sort((a, b) => a - b).join(',');
    payload.schedule_kind = 'cron';
    payload.cron_expr = `${mm} ${hh} * * ${dow}`;
  } else {
    const target = new Date();
    target.setHours(hh, mm, 0, 0);
    if (target.getTime() <= Date.now()) {
      target.setDate(target.getDate() + 1);
    }
    payload.schedule_kind = 'once';
    payload.run_at = target.toISOString();
  }
  savingSchedule.value = true;
  try {
    await request('/api/v1/clock', {
      method: 'POST',
      idempotent: true,
      body: JSON.stringify(payload),
    });
    createAlarmOpen.value = false;
    alarmLabel.value = 'Wake up';
    alarmSpokenMsg.value = '';
    ui.showToast(
      `Alarm set for ${String(hh).padStart(2, '0')}:${String(mm).padStart(2, '0')}`,
      'success',
    );
    await loadSchedules();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    savingSchedule.value = false;
  }
}

// --- Stopwatch with Laps ---
interface StopwatchLap {
  index: number;
  splitMs: number;
  totalMs: number;
}
const swRunning = ref(false);
const swElapsedMs = ref(0);
const swLaps = ref<StopwatchLap[]>([]);
let swStartPerf = 0;
let swAccumMs = 0;
let swRafId: number | null = null;

function swTick() {
  if (!swRunning.value) return;
  swElapsedMs.value = swAccumMs + (performance.now() - swStartPerf);
  swRafId = requestAnimationFrame(swTick);
}

function swStartPause() {
  if (swRunning.value) {
    swAccumMs += performance.now() - swStartPerf;
    swElapsedMs.value = swAccumMs;
    swRunning.value = false;
    if (swRafId !== null) {
      cancelAnimationFrame(swRafId);
      swRafId = null;
    }
  } else {
    swStartPerf = performance.now();
    swRunning.value = true;
    swRafId = requestAnimationFrame(swTick);
  }
}

function swRecordLap() {
  if (!swRunning.value && swElapsedMs.value === 0) return;
  const total = swRunning.value ? swAccumMs + (performance.now() - swStartPerf) : swElapsedMs.value;
  const prevTotal = swLaps.value.length > 0 ? swLaps.value[0].totalMs : 0;
  swLaps.value = [
    { index: swLaps.value.length + 1, splitMs: Math.max(0, total - prevTotal), totalMs: total },
    ...swLaps.value,
  ];
}

function swReset() {
  swRunning.value = false;
  if (swRafId !== null) {
    cancelAnimationFrame(swRafId);
    swRafId = null;
  }
  swAccumMs = 0;
  swElapsedMs.value = 0;
  swLaps.value = [];
}

const swFastestLapIdx = computed(() => {
  if (swLaps.value.length < 2) return -1;
  let best = swLaps.value[0];
  for (const l of swLaps.value) {
    if (l.splitMs < best.splitMs) best = l;
  }
  return best.index;
});

const swSlowestLapIdx = computed(() => {
  if (swLaps.value.length < 2) return -1;
  let worst = swLaps.value[0];
  for (const l of swLaps.value) {
    if (l.splitMs > worst.splitMs) worst = l;
  }
  return worst.index;
});

function formatStopwatch(ms: number): string {
  const totalCs = Math.floor(ms / 10);
  const cs = totalCs % 100;
  const totalSec = Math.floor(totalCs / 100);
  const sec = totalSec % 60;
  const totalMin = Math.floor(totalSec / 60);
  const min = totalMin % 60;
  const hrs = Math.floor(totalMin / 60);
  const core = `${String(min).padStart(2, '0')}:${String(sec).padStart(2, '0')}.${String(cs).padStart(2, '0')}`;
  return hrs > 0 ? `${String(hrs).padStart(2, '0')}:${core}` : core;
}

onMounted(() => {
  void loadSchedules();
  void loadGoals();
  countdownTimer = setInterval(() => {
    nowTickMs.value = Date.now();
  }, 1000);
});

onUnmounted(() => {
  if (countdownTimer) {
    clearInterval(countdownTimer);
    countdownTimer = null;
  }
  if (swRafId !== null) {
    cancelAnimationFrame(swRafId);
    swRafId = null;
  }
});
</script>

<template>
  <div class="schedules-page stack">
    <div class="page-header">
      <div>
        <div class="row">
          <h1 class="page-header-title">Clock &amp; Reminders</h1>
          <BaseBadge tone="neutral">{{ reminderJobs.length }} Reminders</BaseBadge>
          <BaseBadge tone="neutral">{{ alarmJobs.length }} Alarms</BaseBadge>
        </div>
        <p class="page-header-sub">
          Zero-token countdown timers, reminders, recurring alarms, and stopwatch with laps.
        </p>
      </div>
      <div class="row">
        <BaseButton size="sm" :loading="loadingSchedules" @click="loadSchedules">
          <RefreshCw :size="14" />
          Refresh
        </BaseButton>
        <BaseButton
          v-if="activeTab === 'reminders'"
          variant="primary"
          size="sm"
          @click="createScheduleOpen = true"
        >
          <Plus :size="14" />
          New Reminder
        </BaseButton>
        <BaseButton
          v-else-if="activeTab === 'alarms'"
          variant="primary"
          size="sm"
          @click="createAlarmOpen = true"
        >
          <Plus :size="14" />
          New Alarm
        </BaseButton>
      </div>
    </div>

    <div class="segmented" style="width: fit-content">
      <button
        class="segmented-btn"
        :class="{ active: activeTab === 'reminders' }"
        @click="activeTab = 'reminders'"
      >
        <Clock :size="13" />
        Reminders ({{ reminderJobs.length }})
      </button>
      <button
        class="segmented-btn"
        :class="{ active: activeTab === 'alarms' }"
        @click="activeTab = 'alarms'"
      >
        <AlarmClock :size="13" />
        Alarms ({{ alarmJobs.length }})
      </button>
      <button
        class="segmented-btn"
        :class="{ active: activeTab === 'stopwatch' }"
        @click="activeTab = 'stopwatch'"
      >
        <Timer :size="13" />
        Stopwatch
      </button>
      <button
        class="segmented-btn"
        :class="{ active: activeTab === 'goals' }"
        @click="activeTab = 'goals'"
      >
        Goals ({{ goals.filter((g) => g.status === 'active').length }})
      </button>
    </div>

    <!-- REMINDERS & TIMERS TAB -->
    <template v-if="activeTab === 'reminders'">
      <div class="quick-timer-bar">
        <span class="quick-timer-label">
          <Clock :size="13" />
          Quick timer
        </span>
        <div class="preset-row">
          <button
            v-for="mins in [5, 10, 15, 30, 60]"
            :key="mins"
            type="button"
            class="preset-chip"
            :disabled="savingSchedule"
            @click="quickStartTimer(`${mins}m`, mins)"
          >
            {{ mins === 60 ? '1h' : `${mins}m` }}
          </button>
        </div>
      </div>

      <div v-if="loadingSchedules && reminderJobs.length === 0" class="grid-auto">
        <div v-for="i in 3" :key="i" class="skeleton" style="height: 120px" />
      </div>

      <BaseCard v-else-if="reminderJobs.length === 0" padding="lg">
        <div class="empty-state">
          <Clock :size="28" />
          <div class="empty-title">No timers or reminders yet</div>
          <p class="empty-sub">
            Start a quick timer above or click New Reminder to schedule a one-shot or recurring reminder.
          </p>
        </div>
      </BaseCard>

      <div v-else class="grid-auto">
        <BaseCard v-for="s in reminderJobs" :key="s.id">
          <div class="sched-card">
            <div class="row-between">
              <span class="sched-title">{{ s.title }}</span>
              <div class="row">
                <BaseBadge
                  v-if="s.schedule_kind === 'once' && s.status === 'active' && (s.next_run_at || s.run_at)"
                  tone="working"
                  class="countdown-pill"
                >
                  {{ formatCountdown(s.next_run_at || s.run_at) }}
                </BaseBadge>
                <BaseBadge :tone="s.status === 'active' ? 'online' : 'neutral'">
                  {{ s.status }}
                </BaseBadge>
              </div>
            </div>
            <div class="sched-meta">
              <code class="mono">{{ s.cron_expr || (s.next_run_at || s.run_at ? new Date(s.next_run_at || s.run_at || '').toLocaleString() : s.schedule_kind) }}</code>
              <span>· {{ s.timezone }}</span>
            </div>
            <p v-if="s.spoken_message && s.spoken_message !== s.title" class="sched-msg">
              {{ s.spoken_message }}
            </p>
            <div class="sched-footer">
              <span class="sched-kind-tag">
                {{ s.kind === 'timer' ? 'Timer' : s.schedule_kind === 'cron' ? 'Recurring' : 'One-Shot' }}
              </span>
              <div class="row">
                <BaseButton
                  v-if="s.schedule_kind === 'once'"
                  size="sm"
                  variant="ghost"
                  @click="snoozeSchedule(s, 300)"
                >
                  +5m
                </BaseButton>
                <BaseButton size="sm" variant="ghost" @click="toggleSchedulePause(s)">
                  {{ s.status === 'active' ? 'Pause' : 'Resume' }}
                </BaseButton>
                <BaseButton
                  size="sm"
                  variant="ghost"
                  aria-label="Delete reminder"
                  @click="deleteScheduleTarget = s"
                >
                  <Trash2 :size="13" />
                </BaseButton>
              </div>
            </div>
          </div>
        </BaseCard>
      </div>
    </template>

    <!-- ALARMS TAB -->
    <template v-else-if="activeTab === 'alarms'">
      <BaseCard v-if="alarmJobs.length === 0" padding="lg">
        <div class="empty-state">
          <AlarmClock :size="28" />
          <div class="empty-title">No alarms set</div>
          <p class="empty-sub">
            Click New Alarm to set a daily, weekday, or one-time alarm. Loops on the mobile Alarm stream until dismissed.
          </p>
        </div>
      </BaseCard>

      <div v-else class="grid-auto">
        <BaseCard v-for="a in alarmJobs" :key="a.id">
          <div class="sched-card">
            <div class="row-between">
              <span class="alarm-time-display mono" :class="{ muted: a.status !== 'active' }">
                {{ formatAlarmTime(a) }}
              </span>
              <BaseBadge :tone="a.status === 'active' ? 'online' : 'neutral'">
                {{ a.status === 'active' ? 'On' : 'Off' }}
              </BaseBadge>
            </div>
            <div class="sched-title">
              {{ a.title || 'Alarm' }}
            </div>
            <p v-if="a.spoken_message && a.spoken_message !== a.title" class="sched-msg">
              {{ a.spoken_message }}
            </p>
            <div class="sched-meta">
              <span>{{ formatAlarmRepeat(a) }}</span>
              <span>· {{ a.timezone }}</span>
            </div>
            <div class="sched-footer">
              <span class="sched-kind-tag">Alarm</span>
              <div class="row">
                <BaseButton size="sm" variant="ghost" @click="toggleSchedulePause(a)">
                  {{ a.status === 'active' ? 'Turn Off' : 'Turn On' }}
                </BaseButton>
                <BaseButton
                  size="sm"
                  variant="ghost"
                  aria-label="Delete alarm"
                  @click="deleteScheduleTarget = a"
                >
                  <Trash2 :size="13" />
                </BaseButton>
              </div>
            </div>
          </div>
        </BaseCard>
      </div>
    </template>

    <!-- STOPWATCH WITH LAPS TAB -->
    <template v-else-if="activeTab === 'stopwatch'">
      <BaseCard padding="lg">
        <div class="stopwatch-panel">
          <div class="stopwatch-display mono">
            {{ formatStopwatch(swElapsedMs) }}
          </div>
          <div class="stopwatch-controls">
            <BaseButton variant="primary" @click="swStartPause">
              <Pause v-if="swRunning" :size="15" />
              <Play v-else :size="15" />
              {{ swRunning ? 'Pause' : swElapsedMs > 0 ? 'Resume' : 'Start' }}
            </BaseButton>
            <BaseButton
              variant="secondary"
              :disabled="!swRunning && swElapsedMs === 0"
              @click="swRecordLap"
            >
              <Flag :size="14" />
              Lap
            </BaseButton>
            <BaseButton
              variant="ghost"
              :disabled="swElapsedMs === 0 && swLaps.length === 0"
              @click="swReset"
            >
              <RotateCcw :size="14" />
              Reset
            </BaseButton>
          </div>
        </div>
      </BaseCard>

      <BaseCard v-if="swLaps.length > 0">
        <div class="lap-table">
          <div class="lap-row lap-header">
            <span>Lap</span>
            <span>Split</span>
            <span>Total</span>
          </div>
          <div
            v-for="lap in swLaps"
            :key="lap.index"
            class="lap-row"
            :class="{
              fastest: lap.index === swFastestLapIdx,
              slowest: lap.index === swSlowestLapIdx,
            }"
          >
            <span class="lap-num">
              #{{ lap.index }}
              <BaseBadge v-if="lap.index === swFastestLapIdx" tone="online">Fastest</BaseBadge>
              <BaseBadge v-else-if="lap.index === swSlowestLapIdx" tone="danger">Slowest</BaseBadge>
            </span>
            <span class="mono">{{ formatStopwatch(lap.splitMs) }}</span>
            <span class="mono lap-total">{{ formatStopwatch(lap.totalMs) }}</span>
          </div>
        </div>
      </BaseCard>
    </template>

    <!-- GOALS TAB -->
    <template v-else-if="activeTab === 'goals'">
      <BaseCard>
        <form class="stack" @submit.prevent="createGoalQuick">
          <div class="row-between" style="gap: 8px; flex-wrap: wrap">
            <BaseInput
              v-model="newGoalTitle"
              placeholder="New multi-day goal (e.g., Plan Goa trip)"
              style="flex: 2; min-width: 200px"
            />
            <input
              v-model="newGoalTargetDate"
              type="date"
              class="field-input"
              aria-label="Target date"
              style="max-width: 165px"
            />
            <BaseButton type="submit" variant="primary" size="sm" :loading="savingGoal">
              <Plus :size="14" />
              Add Goal
            </BaseButton>
          </div>
          <textarea
            v-model="newGoalChecklistText"
            class="field-input"
            rows="2"
            placeholder="Optional checklist items (one per line)..."
          />
        </form>
      </BaseCard>

      <div v-if="loadingGoals" class="empty-sub">Loading goals…</div>
      <div v-else-if="goals.length === 0" class="empty-sub">
        No goals yet. Add one above or ask Butler in Chat to track a multi-day goal.
      </div>
      <div v-else class="stack">
        <BaseCard v-for="g in goals" :key="g.id">
          <div class="row-between" style="gap: 8px; margin-bottom: 6px">
            <div class="row" style="gap: 8px; align-items: center">
              <strong>{{ g.title }}</strong>
              <BaseBadge :tone="g.status === 'active' ? 'online' : 'neutral'">
                {{ g.status }}
              </BaseBadge>
              <span v-if="g.target_date" class="mono" style="font-size: 12px; opacity: 0.75">
                Due {{ g.target_date }}
              </span>
              <span v-if="g.total_count > 0" style="font-size: 12px; opacity: 0.75">
                {{ g.done_count }}/{{ g.total_count }}
              </span>
            </div>
            <div class="row" style="gap: 6px">
              <BaseButton
                v-if="g.status === 'active'"
                size="sm"
                @click="setGoalStatus(g, 'completed')"
              >
                Complete
              </BaseButton>
              <BaseButton
                v-else
                size="sm"
                @click="setGoalStatus(g, 'active')"
              >
                Reopen
              </BaseButton>
              <BaseButton size="sm" variant="danger" @click="deleteGoalItem(g)">
                Delete
              </BaseButton>
            </div>
          </div>
          <div v-if="g.checklist.length > 0" class="stack" style="gap: 4px; margin-top: 6px">
            <label
              v-for="item in g.checklist"
              :key="item.id"
              class="row"
              style="gap: 8px; align-items: center; cursor: pointer"
            >
              <input
                type="checkbox"
                :checked="item.done"
                @change="toggleGoalChecklistItem(g, item.id)"
              />
              <span :style="item.done ? 'text-decoration: line-through; opacity: 0.6' : ''">
                {{ item.text }}
              </span>
            </label>
          </div>
        </BaseCard>
      </div>
    </template>

    <!-- CREATE TIMER / REMINDER MODAL -->
    <BaseModal
      :open="createScheduleOpen"
      title="New Reminder"
      @close="createScheduleOpen = false"
    >
      <form class="stack" @submit.prevent="createSchedule">
        <div class="segmented" style="width: 100%">
          <button
            v-for="m in (['timer', 'once', 'cron'] as const)"
            :key="m"
            type="button"
            class="segmented-btn"
            style="flex: 1"
            :class="{ active: schedMode === m }"
            @click="schedMode = m"
          >
            {{ m === 'timer' ? 'Timer' : m === 'once' ? 'One-Shot' : 'Recurring' }}
          </button>
        </div>
        <BaseInput
          v-model="schedTitle"
          :label="schedMode === 'timer' ? 'Timer Label' : 'Title'"
          :placeholder="schedMode === 'timer' ? 'Pasta' : 'Take evening meds'"
          required
        />
        <div v-if="schedMode === 'timer'" class="field">
          <div class="row-between">
            <label class="field-label">Duration (minutes)</label>
            <div class="preset-row">
              <button
                v-for="mins in [5, 10, 15, 30, 60]"
                :key="mins"
                type="button"
                class="preset-chip"
                :class="{ active: schedDurationMins === mins }"
                @click="schedDurationMins = mins"
              >
                {{ mins === 60 ? '1h' : `${mins}m` }}
              </button>
            </div>
          </div>
          <input
            v-model.number="schedDurationMins"
            type="number"
            min="1"
            max="10080"
            class="field-input mono"
            required
          />
        </div>
        <div v-else-if="schedMode === 'once'" class="field">
          <label class="field-label">Date &amp; Time</label>
          <input
            v-model="schedRunAtLocal"
            type="datetime-local"
            class="field-input mono"
            required
          />
        </div>
        <div v-else class="field">
          <div class="row-between">
            <label class="field-label">Cron Expression</label>
            <div class="preset-row">
              <button
                v-for="p in cronPresets"
                :key="p.expr"
                type="button"
                class="preset-chip"
                :class="{ active: schedCron === p.expr }"
                @click="schedCron = p.expr"
              >
                {{ p.label }}
              </button>
            </div>
          </div>
          <input
            v-model="schedCron"
            class="field-input mono"
            placeholder="0 9 * * *"
            required
          />
        </div>
        <BaseInput
          v-model="schedMessage"
          label="Spoken Message / Note (optional)"
          placeholder="Spoken aloud on mobile when it rings"
        />
      </form>
      <template #footer>
        <BaseButton @click="createScheduleOpen = false">Cancel</BaseButton>
        <BaseButton variant="primary" :loading="savingSchedule" @click="createSchedule">
          Create
        </BaseButton>
      </template>
    </BaseModal>

    <!-- CREATE ALARM MODAL -->
    <BaseModal
      :open="createAlarmOpen"
      title="New Alarm"
      @close="createAlarmOpen = false"
    >
      <form class="stack" @submit.prevent="createAlarm">
        <div class="field">
          <label class="field-label">Time</label>
          <input
            v-model="alarmTime"
            type="time"
            class="field-input mono alarm-time-input"
            required
          />
        </div>
        <BaseInput
          v-model="alarmLabel"
          label="Label"
          placeholder="Wake up"
          required
        />
        <BaseInput
          v-model="alarmSpokenMsg"
          label="Spoken Message (optional)"
          placeholder="e.g. Good morning, time for gym — loops aloud on mobile until dismissed"
        />
        <div class="field">
          <div class="row-between">
            <label class="field-label">Repeat Days (empty = one-time)</label>
            <div class="preset-row">
              <button
                type="button"
                class="preset-chip"
                @click="alarmDays = [1, 2, 3, 4, 5]"
              >
                Weekdays
              </button>
              <button
                type="button"
                class="preset-chip"
                @click="alarmDays = [0, 1, 2, 3, 4, 5, 6]"
              >
                Daily
              </button>
              <button
                type="button"
                class="preset-chip"
                @click="alarmDays = []"
              >
                Once
              </button>
            </div>
          </div>
          <div class="day-pill-row">
            <button
              v-for="d in alarmDayDefs"
              :key="d.num"
              type="button"
              class="day-pill"
              :class="{ active: alarmDays.includes(d.num) }"
              :title="d.label"
              @click="toggleAlarmDay(d.num)"
            >
              {{ d.short }}
            </button>
          </div>
        </div>
      </form>
      <template #footer>
        <BaseButton @click="createAlarmOpen = false">Cancel</BaseButton>
        <BaseButton variant="primary" :loading="savingSchedule" @click="createAlarm">
          Save Alarm
        </BaseButton>
      </template>
    </BaseModal>

    <!-- DELETE MODAL -->
    <BaseModal
      :open="deleteScheduleTarget !== null"
      title="Delete Reminder"
      @close="deleteScheduleTarget = null"
    >
      <p class="empty-sub">
        Delete <strong>{{ deleteScheduleTarget?.title }}</strong>? This cannot be undone.
      </p>
      <template #footer>
        <BaseButton @click="deleteScheduleTarget = null">Cancel</BaseButton>
        <BaseButton variant="danger" @click="confirmDeleteSchedule">Delete</BaseButton>
      </template>
    </BaseModal>
  </div>
</template>

<style scoped>
.sched-card {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.sched-title {
  font-size: var(--text-base);
  font-weight: 600;
}

.sched-meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.sched-msg {
  margin: 0;
  font-size: var(--text-sm);
  color: var(--text-secondary);
}

.empty-title {
  font-weight: 600;
  color: var(--text-primary);
}

.empty-sub {
  margin: 0;
  font-size: var(--text-sm);
  color: var(--text-secondary);
}

.field {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.field-label {
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--text-secondary);
}

.field-input {
  width: 100%;
  padding: 6px 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background-color: var(--bg-surface);
  color: var(--text-primary);
  font-size: var(--text-sm);
  font-family: inherit;
}

.preset-row {
  display: flex;
  gap: 4px;
  flex-wrap: wrap;
}

.preset-chip {
  padding: 2px 8px;
  font-size: var(--text-2xs);
  border-radius: var(--radius-pill);
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-secondary);
  cursor: pointer;
}

.preset-chip:hover {
  color: var(--text-primary);
  border-color: var(--border-strong);
}

.preset-chip.active {
  background: var(--accent-soft);
  color: var(--accent-primary);
  border-color: color-mix(in srgb, var(--accent-primary) 50%, transparent);
}

.quick-timer-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  padding: 8px 12px;
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
}

.quick-timer-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--text-secondary);
}

.countdown-pill {
  font-variant-numeric: tabular-nums;
}

.sched-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding-top: 8px;
  margin-top: 2px;
  border-top: 1px solid var(--border-subtle);
}

.sched-kind-tag {
  font-size: var(--text-2xs);
  font-weight: 500;
  color: var(--text-secondary);
  text-transform: uppercase;
  letter-spacing: 0.04em;
}

.alarm-time-display {
  font-size: 28px;
  font-weight: 700;
  letter-spacing: -0.02em;
  font-variant-numeric: tabular-nums;
  line-height: 1.1;
}

.alarm-time-display.muted {
  color: var(--text-secondary);
  opacity: 0.65;
}

.alarm-time-input {
  font-size: 22px;
  font-weight: 600;
  padding: 8px 12px;
}

.day-pill-row {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}

.day-pill {
  width: 34px;
  height: 34px;
  border-radius: 50%;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-secondary);
  font-size: var(--text-xs);
  font-weight: 600;
  cursor: pointer;
  transition: background var(--transition-fast), color var(--transition-fast), border-color var(--transition-fast);
}

.day-pill.active {
  background: var(--accent-soft);
  color: var(--accent-primary);
  border-color: color-mix(in srgb, var(--accent-primary) 55%, transparent);
}

.stopwatch-panel {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--space-4);
  padding: var(--space-4) 0;
}

.stopwatch-display {
  font-size: 52px;
  font-weight: 700;
  letter-spacing: -0.02em;
  font-variant-numeric: tabular-nums;
  color: var(--text-primary);
}

.stopwatch-controls {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.lap-table {
  display: flex;
  flex-direction: column;
}

.lap-row {
  display: grid;
  grid-template-columns: 1fr auto auto;
  gap: var(--space-4);
  align-items: center;
  padding: 8px 10px;
  border-bottom: 1px solid var(--border-subtle);
  font-size: var(--text-sm);
  font-variant-numeric: tabular-nums;
}

.lap-row:last-child {
  border-bottom: none;
}

.lap-header {
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--text-secondary);
  text-transform: uppercase;
  letter-spacing: 0.04em;
}

.lap-num {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-weight: 600;
}

.lap-total {
  color: var(--text-secondary);
}

.lap-row.fastest {
  color: var(--status-online);
}

.lap-row.slowest {
  color: var(--status-danger);
}
</style>
