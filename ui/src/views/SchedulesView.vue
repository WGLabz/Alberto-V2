<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue';
import {
  AlertTriangle,
  Clock,
  Compass,
  History,
  Play,
  Plus,
  RefreshCw,
  Sparkles,
  Trash2,
  FlaskConical,
  Pencil,
} from 'lucide-vue-next';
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
  target_agent_id?: string | null;
  cron_expr?: string;
  run_at?: string;
  next_run_at?: string;
  timezone: string;
  status: string;
  prompt_or_message: string;
}

interface QuietHours {
  enabled: boolean;
  start: string;
  end: string;
}

interface ScoutRow {
  id: string;
  name: string;
  schedule_job_id: string;
  target_integration_bot_id: string;
  target_bot_ids?: string[];
  routing_mode?: 'auto' | 'pinned';
  thinking_mode?: 'fast' | 'butler' | 'deep';
  fetch_prompt: string;
  analysis_prompt: string;
  soul_md: string;
  cron_expr: string;
  timezone: string;
  next_run_at?: string;
  last_run_at?: string;
  last_run_status?: string;
  last_run_summary?: string;
  consecutive_failures: number;
  diff_only: boolean;
  enabled: boolean;
  quiet_hours?: QuietHours | null;
  llm_endpoint_id?: string | null;
  model_name?: string | null;
}

interface ScoutPromptAnalysis {
  status: 'good' | 'needs_changes';
  matched_bots: string[];
  missing_capabilities: string[];
  warnings: string[];
  suggested_fetch_prompt: string;
  suggested_analysis_prompt: string;
  recommended_thinking_mode: 'fast' | 'butler' | 'deep';
  used_fallback?: boolean;
}

interface ScoutRunRow {
  id: string;
  started_at: string;
  duration_ms: number;
  status: string;
  diff_changed: boolean;
  butler_notified: boolean;
  memory_submitted: boolean;
  summary: string;
  error?: string | null;
}

interface ScoutTestResult {
  run_id: string;
  scout_id: string;
  status: string;
  dry_run: boolean;
  duration_ms: number;
  queried_bots?: string[];
  thinking_mode?: string;
  fetched_preview: string;
  diff_changed: boolean;
  quiet_hours_active?: boolean;
  suppress_push?: boolean;
  notify_butler: boolean;
  publish_attention?: boolean;
  title?: string;
  severity?: string;
  butler_summary: string;
  details_md?: string;
  details_html?: string;
  memory_candidate?: string | null;
  summary: string;
  error?: string;
}

interface AgentOption {
  id: string;
  name: string;
  category: string;
  role: string;
}

interface EndpointOption {
  id: string;
  display_name: string;
  default_model?: string;
  enabled: boolean;
}

const { request } = useApi();
const ui = useUiStore();

const activeTab = ref<'scouts' | 'schedules'>('scouts');

// --- Schedules state ---
const schedules = ref<ScheduleRow[]>([]);
const loadingSchedules = ref(true);
const createScheduleOpen = ref(false);
const savingSchedule = ref(false);
const deleteScheduleTarget = ref<ScheduleRow | null>(null);
const schedTitle = ref('');
const schedCron = ref('0 9 * * *');
const schedMessage = ref('');

// --- Scouts state ---
const scouts = ref<ScoutRow[]>([]);
const loadingScouts = ref(true);
const integrationBots = ref<AgentOption[]>([]);
const llmEndpoints = ref<EndpointOption[]>([]);

const scoutModalOpen = ref(false);
const editingScoutId = ref<string | null>(null);
const savingScout = ref(false);
const scoutStep = ref<1 | 2 | 3>(1);

const scoutWizardSteps = [
  { step: 1 as const, label: '1. Basics & Schedule' },
  { step: 2 as const, label: '2. Prompts & Minion Audit' },
  { step: 3 as const, label: '3. Runtime & Quiet Hours' },
];

function goToScoutStep(target: 1 | 2 | 3) {
  if (target > 1) {
    if (!sName.value.trim() || !sCron.value.trim()) {
      ui.showToast('Enter a unique Scout name and cron schedule first', 'danger');
      return;
    }
    if (sRoutingMode.value === 'pinned' && sPinnedBotIds.value.length === 0) {
      ui.showToast('Select at least one bot or switch routing to Auto (from prompt)', 'danger');
      return;
    }
  }
  scoutStep.value = target;
}

const sName = ref('');
const sCron = ref('0 2 * * *');
const sRoutingMode = ref<'auto' | 'pinned'>('auto');
const sPinnedBotIds = ref<string[]>([]);
const sThinkingMode = ref<'fast' | 'butler' | 'deep'>('fast');
const sFetchPrompt = ref('Provide a concise current status and inventory summary.');
const sAnalysisPrompt = ref(
  'Analyze the fetched data. Publish an Attention Hub briefing if actionable. Extract durable personal facts (devices, rooms, preferences, projects) for Memory.',
);
const sSoulMd = ref('');
const sDiffOnly = ref(true);
const sEnabled = ref(true);
const sQuietEnabled = ref(true);
const sQuietStart = ref('22:00');
const sQuietEnd = ref('07:00');
const sEndpointId = ref('');
const sModelName = ref('');

const analyzingPrompt = ref(false);
const promptAnalysis = ref<ScoutPromptAnalysis | null>(null);

const scoutPresets = [
  {
    label: 'Morning Briefing',
    name: 'Morning Briefing',
    cron: '30 7 * * *',
    thinking: 'fast' as const,
    diffOnly: false,
    fetch:
      'Gather today’s calendar schedule, local weather forecast, and any urgent unread emails.',
    analysis:
      'Create a concise Morning Briefing with sections for Schedule, Weather, and Urgent Emails. Always publish with severity info (or urgent if there is a critical deadline today).',
  },
  {
    label: 'Critical Emails',
    name: 'Critical Emails',
    cron: '0 */2 * * *',
    thinking: 'fast' as const,
    diffOnly: true,
    fetch: 'List important unread emails from the last 12 hours (bills, banking, travel, security, deadlines).',
    analysis:
      'Ignore promos and newsletters. Publish an Attention Hub briefing ONLY if there is a bill, payment due, subscription change, security alert, or direct urgent message. Set severity urgent for same-day deadlines.',
  },
  {
    label: 'Morning Calendar',
    name: 'Morning Calendar',
    cron: '0 8 * * *',
    thinking: 'fast' as const,
    diffOnly: false,
    fetch: 'List all calendar events scheduled for today with times and locations.',
    analysis:
      'Publish a crisp agenda briefing for today if there is at least 1 event. Highlight any back-to-back conflicts as warning.',
  },
  {
    label: 'Morning Weather',
    name: 'Morning Weather',
    cron: '15 7 * * *',
    thinking: 'fast' as const,
    diffOnly: false,
    fetch: 'Get today’s weather forecast including high/low temperature, rain probability, and advisories.',
    analysis:
      'Publish a short weather briefing with clothing/umbrella advice. Mark warning if heavy rain or extreme heat is expected.',
  },
  {
    label: 'Smart Home Watch',
    name: 'Smart Home Watch',
    cron: '0 2 * * *',
    thinking: 'fast' as const,
    diffOnly: true,
    fetch: 'Summarize current smart home sensor, door, and climate states.',
    analysis:
      'Alert only on anomalies (unlocked doors, offline sensors, abnormal temperature). Extract stable room/device inventory to Memory.',
  },
];

function applyScoutPreset(p: (typeof scoutPresets)[number]) {
  sName.value = p.name;
  sCron.value = p.cron;
  sRoutingMode.value = 'auto';
  sPinnedBotIds.value = [];
  sThinkingMode.value = p.thinking;
  sDiffOnly.value = p.diffOnly;
  sFetchPrompt.value = p.fetch;
  sAnalysisPrompt.value = p.analysis;
  promptAnalysis.value = null;
}

function togglePinnedBot(botId: string) {
  if (sPinnedBotIds.value.includes(botId)) {
    sPinnedBotIds.value = sPinnedBotIds.value.filter((id) => id !== botId);
  } else {
    sPinnedBotIds.value = [...sPinnedBotIds.value, botId];
  }
}

function thinkingModeLabel(mode?: string): string {
  if (mode === 'deep') return 'Deep (Bot + Analysis)';
  if (mode === 'butler') return 'Analysis only';
  return 'Fast (All off)';
}

function scoutRoutingLabel(sc: ScoutRow): string {
  const ids = sc.target_bot_ids && sc.target_bot_ids.length > 0
    ? sc.target_bot_ids
    : (sc.target_integration_bot_id ? [sc.target_integration_bot_id] : []);
  if (ids.length === 0) return 'Auto (from prompt)';
  return ids.join(', ');
}

async function analyzeDraftPrompt() {
  analyzingPrompt.value = true;
  promptAnalysis.value = null;
  try {
    promptAnalysis.value = await request<ScoutPromptAnalysis>('/api/v1/scouts/analyze-prompt', {
      method: 'POST',
      body: JSON.stringify({
        name: sName.value.trim(),
        fetch_prompt: sFetchPrompt.value.trim(),
        analysis_prompt: sAnalysisPrompt.value.trim(),
        cron_expr: sCron.value.trim(),
        thinking_mode: sThinkingMode.value,
        target_bot_ids: sRoutingMode.value === 'pinned' ? sPinnedBotIds.value : [],
      }),
    });
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    analyzingPrompt.value = false;
  }
}

function applyPromptSuggestions() {
  if (!promptAnalysis.value) return;
  if (promptAnalysis.value.suggested_fetch_prompt) {
    sFetchPrompt.value = promptAnalysis.value.suggested_fetch_prompt;
  }
  if (promptAnalysis.value.suggested_analysis_prompt) {
    sAnalysisPrompt.value = promptAnalysis.value.suggested_analysis_prompt;
  }
  if (promptAnalysis.value.recommended_thinking_mode) {
    sThinkingMode.value = promptAnalysis.value.recommended_thinking_mode;
  }
  ui.showToast('Applied Briefing Minion suggestions', 'success');
}

const deleteScoutTarget = ref<ScoutRow | null>(null);

// Test / Dry-Run modal
const testModalOpen = ref(false);
const testingScout = ref<ScoutRow | null>(null);
const testRunning = ref(false);
const testResult = ref<ScoutTestResult | null>(null);

// Run History modal
const historyModalOpen = ref(false);
const historyScout = ref<ScoutRow | null>(null);
const historyLoading = ref(false);
const historyRuns = ref<ScoutRunRow[]>([]);

const cronPresets = [
  { label: 'Hourly', expr: '0 * * * *' },
  { label: 'Morning (8am)', expr: '0 8 * * *' },
  { label: 'Nightly (2am)', expr: '0 2 * * *' },
  { label: 'Weekly (Mon 9am)', expr: '0 9 * * 1' },
];

const loading = computed(() => loadingScouts.value || loadingSchedules.value);

async function loadAll() {
  await Promise.all([loadScouts(), loadSchedules(), loadOptions()]);
}

async function loadOptions() {
  try {
    const [agentsRes, epsRes] = await Promise.all([
      request<{ items: AgentOption[] }>('/api/v1/agents'),
      request<{ items: EndpointOption[] }>('/api/v1/llm-endpoints'),
    ]);
    integrationBots.value = (agentsRes.items ?? []).filter(
      (a) =>
        a.role !== 'master' &&
        a.category !== 'minion' &&
        a.category !== 'scout' &&
        a.category !== 'soul_planner',
    );
    llmEndpoints.value = (epsRes.items ?? []).filter((e) => e.enabled);
  } catch {
    // Non-fatal
  }
}

async function loadScouts() {
  loadingScouts.value = true;
  try {
    const res = await request<{ items: ScoutRow[] }>('/api/v1/scouts');
    scouts.value = res.items ?? [];
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    loadingScouts.value = false;
  }
}

async function loadSchedules() {
  loadingSchedules.value = true;
  try {
    const res = await request<{ items: ScheduleRow[] }>('/api/v1/schedules');
    schedules.value = (res.items ?? []).filter(
      (s) => !(s.target_agent_id ?? '').startsWith('scout_'),
    );
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    loadingSchedules.value = false;
  }
}

function openCreateScout() {
  editingScoutId.value = null;
  scoutStep.value = 1;
  sName.value = '';
  sCron.value = '0 8 * * *';
  sRoutingMode.value = 'auto';
  sPinnedBotIds.value = [];
  sThinkingMode.value = 'fast';
  sFetchPrompt.value = 'Provide a concise current status and inventory summary.';
  sAnalysisPrompt.value =
    'Analyze the fetched data. Publish an Attention Hub briefing if actionable. Extract durable personal facts (devices, rooms, preferences, projects) for Memory.';
  sSoulMd.value = '';
  sDiffOnly.value = true;
  sEnabled.value = true;
  sQuietEnabled.value = true;
  sQuietStart.value = '22:00';
  sQuietEnd.value = '07:00';
  sEndpointId.value = '';
  sModelName.value = '';
  promptAnalysis.value = null;
  scoutModalOpen.value = true;
}

function openEditScout(scout: ScoutRow) {
  editingScoutId.value = scout.id;
  scoutStep.value = 1;
  sName.value = scout.name;
  sCron.value = scout.cron_expr || '0 8 * * *';
  const pinned =
    scout.target_bot_ids && scout.target_bot_ids.length > 0
      ? [...scout.target_bot_ids]
      : scout.target_integration_bot_id
        ? [scout.target_integration_bot_id]
        : [];
  sRoutingMode.value = pinned.length > 0 ? 'pinned' : 'auto';
  sPinnedBotIds.value = pinned;
  sThinkingMode.value = scout.thinking_mode || 'fast';
  sFetchPrompt.value = scout.fetch_prompt || '';
  sAnalysisPrompt.value = scout.analysis_prompt || '';
  sSoulMd.value = scout.soul_md || '';
  sDiffOnly.value = scout.diff_only;
  sEnabled.value = scout.enabled;
  sQuietEnabled.value = Boolean(scout.quiet_hours?.enabled);
  sQuietStart.value = scout.quiet_hours?.start || '22:00';
  sQuietEnd.value = scout.quiet_hours?.end || '07:00';
  sEndpointId.value = scout.llm_endpoint_id || '';
  sModelName.value = scout.model_name || '';
  promptAnalysis.value = null;
  scoutModalOpen.value = true;
}

async function saveScout() {
  if (!sName.value.trim() || !sCron.value.trim()) {
    ui.showToast('Unique name and cron expression are required', 'danger');
    return;
  }
  if (sRoutingMode.value === 'pinned' && sPinnedBotIds.value.length === 0) {
    ui.showToast('Select at least one bot or switch routing to Auto (from prompt)', 'danger');
    return;
  }
  savingScout.value = true;
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  const pinnedIds = sRoutingMode.value === 'pinned' ? [...sPinnedBotIds.value] : [];
  const payload = {
    name: sName.value.trim(),
    cron_expr: sCron.value.trim(),
    timezone: tz,
    target_integration_bot_id: pinnedIds[0] ?? '',
    target_bot_ids: pinnedIds,
    thinking_mode: sThinkingMode.value,
    fetch_prompt: sFetchPrompt.value.trim(),
    analysis_prompt: sAnalysisPrompt.value.trim(),
    llm_endpoint_id: sEndpointId.value || null,
    model_name: sModelName.value.trim() || null,
    diff_only: sDiffOnly.value,
    enabled: sEnabled.value,
    quiet_hours: {
      enabled: sQuietEnabled.value,
      start: sQuietStart.value || '22:00',
      end: sQuietEnd.value || '07:00',
    },
  };
  try {
    if (editingScoutId.value) {
      await request(`/api/v1/scouts/${encodeURIComponent(editingScoutId.value)}`, {
        method: 'PUT',
        body: JSON.stringify(payload),
      });
      if (sSoulMd.value.trim()) {
        await request(`/api/v1/scouts/${encodeURIComponent(editingScoutId.value)}/soul`, {
          method: 'PUT',
          body: JSON.stringify({ soul_md: sSoulMd.value }),
        });
      }
      ui.showToast('Scout updated', 'success');
    } else {
      await request('/api/v1/scouts', {
        method: 'POST',
        body: JSON.stringify({
          ...payload,
          soul_md: sSoulMd.value.trim() || null,
        }),
      });
      ui.showToast('Scout created and added to Scout Town', 'success');
    }
    scoutModalOpen.value = false;
    await loadAll();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    savingScout.value = false;
  }
}

async function confirmDeleteScout() {
  if (!deleteScoutTarget.value) return;
  const target = deleteScoutTarget.value;
  try {
    await request(`/api/v1/scouts/${encodeURIComponent(target.id)}`, { method: 'DELETE' });
    scouts.value = scouts.value.filter((s) => s.id !== target.id);
    deleteScoutTarget.value = null;
    ui.showToast(`Scout '${target.name}' removed from Scout Town`, 'info');
    await loadSchedules();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function runScoutTest(scout: ScoutRow, dryRun: boolean) {
  testingScout.value = scout;
  testResult.value = null;
  testModalOpen.value = true;
  testRunning.value = true;
  try {
    const res = await request<ScoutTestResult>(
      `/api/v1/scouts/${encodeURIComponent(scout.id)}/test`,
      {
        method: 'POST',
        body: JSON.stringify({ dry_run: dryRun }),
      },
    );
    testResult.value = res;
    if (!dryRun) {
      await loadScouts();
    }
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
    testModalOpen.value = false;
  } finally {
    testRunning.value = false;
  }
}

async function openHistory(scout: ScoutRow) {
  historyScout.value = scout;
  historyRuns.value = [];
  historyModalOpen.value = true;
  historyLoading.value = true;
  try {
    const res = await request<{ items: ScoutRunRow[] }>(
      `/api/v1/scouts/${encodeURIComponent(scout.id)}/runs`,
    );
    historyRuns.value = res.items ?? [];
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    historyLoading.value = false;
  }
}

const schedMode = ref<'timer' | 'once' | 'cron'>('timer');
const schedDurationMins = ref<number>(10);
const schedRunAtLocal = ref('');
const nowTickMs = ref(Date.now());
let countdownTimer: ReturnType<typeof setInterval> | null = null;

function formatCountdown(iso?: string): string {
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
    await request('/api/v1/schedules', {
      method: 'POST',
      idempotent: true,
      body: JSON.stringify({
        title: `Timer: ${label}`,
        schedule_kind: 'once',
        delay_seconds: Math.max(1, Math.round(minutes * 60)),
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC',
        action_mode: 'deterministic_notify',
        prompt_or_message: `${label} timer (${minutes}m) finished.`,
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

async function snoozeSchedule(s: ScheduleRow, delaySeconds = 300) {
  try {
    await request(`/api/v1/schedules/${encodeURIComponent(s.id)}`, {
      method: 'PATCH',
      body: JSON.stringify({ delay_seconds: delaySeconds, status: 'active' }),
    });
    ui.showToast(`Snoozed "${s.title}" by ${Math.round(delaySeconds / 60)}m`, 'info');
    await loadSchedules();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function toggleSchedulePause(s: ScheduleRow) {
  const nextStatus = s.status === 'paused' ? 'active' : 'paused';
  try {
    await request(`/api/v1/schedules/${encodeURIComponent(s.id)}`, {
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
    title: schedMode.value === 'timer' && !title.toLowerCase().startsWith('timer:') ? `Timer: ${title}` : title,
    schedule_kind: schedMode.value === 'cron' ? 'cron' : 'once',
    timezone: tz,
    action_mode: 'deterministic_notify',
    prompt_or_message: msg,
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
    await request('/api/v1/schedules', {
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
    await request(`/api/v1/schedules/${encodeURIComponent(target.id)}`, { method: 'DELETE' });
    schedules.value = schedules.value.filter((s) => s.id !== target.id);
    deleteScheduleTarget.value = null;
    ui.showToast('Schedule deleted', 'info');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

onMounted(() => {
  void loadAll();
  countdownTimer = setInterval(() => {
    nowTickMs.value = Date.now();
  }, 1000);
});

onUnmounted(() => {
  if (countdownTimer) {
    clearInterval(countdownTimer);
    countdownTimer = null;
  }
});
</script>

<template>
  <div class="schedules-page stack">
    <div class="page-header">
      <div>
        <div class="row">
          <h1 class="page-header-title">Scouts &amp; Reminders</h1>
          <BaseBadge tone="working">{{ scouts.length }} Scouts</BaseBadge>
          <BaseBadge tone="neutral">{{ schedules.length }} Reminders</BaseBadge>
        </div>
        <p class="page-header-sub">
          Non-chat periodic Scouts (living in Scout Town) and zero-token timers &amp; reminders.
        </p>
      </div>
      <div class="row">
        <BaseButton size="sm" :loading="loading" @click="loadAll">
          <RefreshCw :size="14" />
          Refresh
        </BaseButton>
        <BaseButton
          v-if="activeTab === 'scouts'"
          variant="primary"
          size="sm"
          @click="openCreateScout"
        >
          <Plus :size="14" />
          New Scout
        </BaseButton>
        <BaseButton
          v-else
          variant="primary"
          size="sm"
          @click="createScheduleOpen = true"
        >
          <Plus :size="14" />
          New Reminder
        </BaseButton>
      </div>
    </div>

    <div class="segmented" style="width: fit-content">
      <button
        class="segmented-btn"
        :class="{ active: activeTab === 'scouts' }"
        @click="activeTab = 'scouts'"
      >
        <Compass :size="13" />
        Scouts ({{ scouts.length }})
      </button>
      <button
        class="segmented-btn"
        :class="{ active: activeTab === 'schedules' }"
        @click="activeTab = 'schedules'"
      >
        <Clock :size="13" />
        Reminders ({{ schedules.length }})
      </button>
    </div>

    <!-- SCOUTS TAB -->
    <template v-if="activeTab === 'scouts'">
      <div v-if="loadingScouts && scouts.length === 0" class="grid-auto">
        <div v-for="i in 3" :key="i" class="skeleton" style="height: 150px" />
      </div>

      <BaseCard v-else-if="scouts.length === 0" padding="lg">
        <div class="empty-state">
          <Compass :size="28" />
          <div class="empty-title">No Scouts in Scout Town yet</div>
          <p class="empty-sub">
            Create a Scout to periodically check an integration bot, analyze changes, alert Master
            Butler, and sync durable facts to Memory.
          </p>
          <BaseButton variant="primary" size="sm" @click="openCreateScout">
            <Plus :size="14" />
            Create First Scout
          </BaseButton>
        </div>
      </BaseCard>

      <div v-else class="grid-auto">
        <BaseCard v-for="sc in scouts" :key="sc.id">
          <div class="sched-card">
            <div class="row-between">
              <div class="row">
                <Compass :size="15" />
                <span class="sched-title">{{ sc.name }}</span>
              </div>
              <div class="row">
                <BaseBadge v-if="sc.consecutive_failures >= 3" tone="danger">
                  <AlertTriangle :size="11" />
                  {{ sc.consecutive_failures }} fails
                </BaseBadge>
                <BaseBadge :tone="sc.enabled ? 'online' : 'neutral'">
                  {{ sc.enabled ? 'active' : 'paused' }}
                </BaseBadge>
              </div>
            </div>

            <div class="sched-meta">
              <code class="mono">{{ sc.cron_expr }}</code>
              <span>·</span>
              <span>Bots: <code>{{ scoutRoutingLabel(sc) }}</code></span>
              <span>· {{ thinkingModeLabel(sc.thinking_mode) }}</span>
              <span v-if="sc.diff_only">· diff-only</span>
            </div>

            <p class="sched-msg">
              {{ sc.last_run_summary || sc.analysis_prompt }}
            </p>

            <div class="row-between scout-actions">
              <div class="row">
                <BaseButton size="sm" @click="runScoutTest(sc, true)">
                  <FlaskConical :size="13" />
                  Test
                </BaseButton>
                <BaseButton size="sm" @click="runScoutTest(sc, false)">
                  <Play :size="13" />
                  Run
                </BaseButton>
                <BaseButton size="sm" @click="openHistory(sc)">
                  <History :size="13" />
                  Runs
                </BaseButton>
              </div>
              <div class="row">
                <BaseButton size="sm" variant="ghost" @click="openEditScout(sc)">
                  <Pencil :size="13" />
                </BaseButton>
                <BaseButton size="sm" variant="ghost" @click="deleteScoutTarget = sc">
                  <Trash2 :size="13" />
                </BaseButton>
              </div>
            </div>
          </div>
        </BaseCard>
      </div>
    </template>

    <!-- REMINDERS TAB -->
    <template v-else>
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

      <div v-if="loadingSchedules && schedules.length === 0" class="grid-auto">
        <div v-for="i in 3" :key="i" class="skeleton" style="height: 120px" />
      </div>

      <BaseCard v-else-if="schedules.length === 0" padding="lg">
        <div class="empty-state">
          <Clock :size="28" />
          <div class="empty-title">No timers or reminders yet</div>
          <p class="empty-sub">
            Start a quick timer above or click New Reminder to schedule a one-shot or recurring reminder.
          </p>
        </div>
      </BaseCard>

      <div v-else class="grid-auto">
        <BaseCard v-for="s in schedules" :key="s.id">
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
            <p v-if="s.prompt_or_message && s.prompt_or_message !== s.title" class="sched-msg">
              {{ s.prompt_or_message }}
            </p>
            <div class="sched-footer">
              <span class="sched-kind-tag">
                {{ s.schedule_kind === 'cron' ? 'Recurring' : s.title.toLowerCase().startsWith('timer:') ? 'Timer' : 'One-Shot' }}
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
                  {{ s.status === 'paused' ? 'Resume' : 'Pause' }}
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

    <!-- CREATE / EDIT SCOUT MODAL (3-Step Wizard) -->
    <BaseModal
      :open="scoutModalOpen"
      :title="editingScoutId ? 'Edit Scout' : 'Create Scout'"
      size="lg"
      @close="scoutModalOpen = false"
    >
      <div class="wizard-stepper" role="tablist">
        <button
          v-for="st in scoutWizardSteps"
          :key="st.step"
          type="button"
          class="wizard-step"
          :class="{ active: scoutStep === st.step, done: scoutStep > st.step }"
          @click="goToScoutStep(st.step)"
        >
          {{ st.label }}
        </button>
      </div>

      <form class="stack scout-form" @submit.prevent="saveScout">
        <!-- STEP 1: BASICS, ROUTING & SCHEDULE -->
        <template v-if="scoutStep === 1">
          <div v-if="!editingScoutId" class="field">
            <label class="field-label">Quick Presets</label>
            <div class="row preset-row" style="flex-wrap: wrap">
              <button
                v-for="pr in scoutPresets"
                :key="pr.label"
                type="button"
                class="preset-chip"
                @click="applyScoutPreset(pr)"
              >
                {{ pr.label }}
              </button>
            </div>
          </div>

          <BaseInput
            v-model="sName"
            label="Unique Scout Name"
            placeholder="e.g., Morning Briefing, Critical Emails"
            required
          />

          <div class="field">
            <div class="row-between">
              <label class="field-label">Bot Routing</label>
              <div class="row preset-row">
                <button
                  type="button"
                  class="preset-chip"
                  :class="{ active: sRoutingMode === 'auto' }"
                  @click="sRoutingMode = 'auto'"
                >
                  Auto (from prompt)
                </button>
                <button
                  type="button"
                  class="preset-chip"
                  :class="{ active: sRoutingMode === 'pinned' }"
                  @click="sRoutingMode = 'pinned'"
                >
                  Pinned Bots
                </button>
              </div>
            </div>
            <p v-if="sRoutingMode === 'auto'" class="empty-sub" style="text-align: left">
              Scout automatically chooses 1–3 matching specialist bots from your prompt on each run.
            </p>
            <div v-else class="bot-chip-grid">
              <label v-for="b in integrationBots" :key="b.id" class="check-label bot-chip">
                <input
                  type="checkbox"
                  :checked="sPinnedBotIds.includes(b.id)"
                  @change="togglePinnedBot(b.id)"
                />
                <span>{{ b.name }}</span>
              </label>
            </div>
          </div>

          <div class="field">
            <div class="row-between">
              <label class="field-label">Cron Schedule</label>
              <div class="row preset-row">
                <button
                  v-for="p in cronPresets"
                  :key="p.expr"
                  type="button"
                  class="preset-chip"
                  @click="sCron = p.expr"
                >
                  {{ p.label }}
                </button>
              </div>
            </div>
            <input v-model="sCron" class="field-input mono" placeholder="0 8 * * *" required />
          </div>
        </template>

        <!-- STEP 2: PROMPTS & BRIEFING MINION AUDIT -->
        <template v-else-if="scoutStep === 2">
          <div class="field">
            <label class="field-label">Fetch Prompt (what data to gather from matching bot(s))</label>
            <textarea v-model="sFetchPrompt" rows="3" class="field-input" />
          </div>

          <div class="field">
            <div class="row-between">
              <label class="field-label">Analysis Prompt (prompt.md — alert criteria &amp; briefing structure)</label>
              <BaseButton
                type="button"
                size="sm"
                variant="secondary"
                :loading="analyzingPrompt"
                @click="analyzeDraftPrompt"
              >
                <Sparkles :size="13" />
                Analyze &amp; Refine Prompt
              </BaseButton>
            </div>
            <textarea v-model="sAnalysisPrompt" rows="4" class="field-input" />
          </div>

          <div v-if="promptAnalysis" class="test-block" :class="{ err: promptAnalysis.status !== 'good' }">
            <div class="row-between" style="margin-bottom: 6px">
              <BaseBadge :tone="promptAnalysis.status === 'good' ? 'online' : 'approval'">
                {{ promptAnalysis.status === 'good' ? 'Prompt looks good' : 'Suggestions available' }}
              </BaseBadge>
              <BaseButton
                type="button"
                size="sm"
                variant="primary"
                @click="applyPromptSuggestions"
              >
                Apply Suggestions
              </BaseButton>
            </div>
            <div v-if="promptAnalysis.matched_bots.length > 0" class="id-label">
              Matched bots: <code>{{ promptAnalysis.matched_bots.join(', ') }}</code>
            </div>
            <div v-if="promptAnalysis.missing_capabilities.length > 0" class="err-text id-label">
              Missing integrations: {{ promptAnalysis.missing_capabilities.join('; ') }}
            </div>
            <ul v-if="promptAnalysis.warnings.length > 0" style="margin: 6px 0 0 16px; font-size: 12px">
              <li v-for="(w, idx) in promptAnalysis.warnings" :key="idx">{{ w }}</li>
            </ul>
          </div>
        </template>

        <!-- STEP 3: THINKING MODE, MODEL & QUIET HOURS -->
        <template v-else>
          <div class="field">
            <label class="field-label">Thinking Mode (BKL-05)</label>
            <select v-model="sThinkingMode" class="field-input">
              <option value="fast">Fast (All off — default, lowest oMLX load)</option>
              <option value="butler">Analysis only (Bots fast, Scout analysis thinks)</option>
              <option value="deep">Deep (Bot + Analysis both think)</option>
            </select>
          </div>

          <div class="two-col">
            <div class="field">
              <label class="field-label">LLM Endpoint (optional)</label>
              <select v-model="sEndpointId" class="field-input">
                <option value="">Default Specialist Endpoint</option>
                <option v-for="ep in llmEndpoints" :key="ep.id" :value="ep.id">
                  {{ ep.display_name }}
                </option>
              </select>
            </div>
            <BaseInput
              v-model="sModelName"
              label="Model Override (optional)"
              placeholder="e.g., gemma-4-12B-it-MLX-4bit"
            />
          </div>

          <div class="toggle-row">
            <label class="check-label">
              <input v-model="sDiffOnly" type="checkbox" />
              Diff-only (skip LLM when unchanged)
            </label>
            <label class="check-label">
              <input v-model="sEnabled" type="checkbox" />
              Enabled
            </label>
          </div>

          <div class="toggle-row">
            <label class="check-label">
              <input v-model="sQuietEnabled" type="checkbox" />
              Quiet Hours (save silently to Attention Hub; mute push unless urgent)
            </label>
            <div v-if="sQuietEnabled" class="row">
              <input v-model="sQuietStart" type="time" class="field-input time-in" />
              <span>to</span>
              <input v-model="sQuietEnd" type="time" class="field-input time-in" />
            </div>
          </div>

          <div class="field">
            <div class="row-between">
              <label class="field-label">Personality (soul.md)</label>
              <BaseButton
                v-if="editingScoutId"
                type="button"
                size="sm"
                @click="$router.push(`/souls?id=${encodeURIComponent(editingScoutId)}`)"
              >
                <Sparkles :size="13" />
                Edit Soul in Souls →
              </BaseButton>
            </div>
            <p class="empty-sub" style="text-align: left">
              Personalities are managed in the dedicated <strong>Agents &amp; Souls</strong> page with your Town Planner.
            </p>
          </div>
        </template>
      </form>
      <template #footer>
        <BaseButton v-if="scoutStep === 1" @click="scoutModalOpen = false">Cancel</BaseButton>
        <BaseButton v-else @click="scoutStep = (scoutStep - 1) as 1 | 2">Back</BaseButton>

        <BaseButton
          v-if="scoutStep < 3"
          variant="primary"
          @click="goToScoutStep((scoutStep + 1) as 2 | 3)"
        >
          Next →
        </BaseButton>
        <BaseButton v-else variant="primary" :loading="savingScout" @click="saveScout">
          {{ editingScoutId ? 'Save Changes' : 'Create Scout' }}
        </BaseButton>
      </template>
    </BaseModal>

    <!-- TEST / DRY-RUN MODAL -->
    <BaseModal
      :open="testModalOpen"
      :title="testingScout ? `Test Scout: ${testingScout.name}` : 'Test Scout'"
      size="lg"
      @close="testModalOpen = false"
    >
      <div v-if="testRunning" class="empty-state">
        <RefreshCw :size="22" class="spin" />
        <div class="empty-sub">Querying integration bot and running analysis…</div>
      </div>
      <div v-else-if="testResult" class="stack test-results">
        <div class="row-between">
          <BaseBadge :tone="testResult.status === 'error' ? 'danger' : 'online'">
            {{ testResult.status }} ({{ testResult.duration_ms }}ms)
          </BaseBadge>
          <BaseBadge :tone="testResult.dry_run ? 'neutral' : 'working'">
            {{ testResult.dry_run ? 'Dry-Run (no side effects)' : 'Live Run' }}
          </BaseBadge>
        </div>
        <div v-if="testResult.error" class="test-block err">
          <strong>Error:</strong> {{ testResult.error }}
        </div>
        <div class="test-block">
          <div class="field-label">Summary</div>
          <div>{{ testResult.summary }}</div>
        </div>
        <div v-if="testResult.queried_bots && testResult.queried_bots.length > 0" class="test-block">
          <div class="field-label">Queried Bot(s)</div>
          <code>{{ testResult.queried_bots.join(', ') }}</code>
        </div>
        <div class="test-block">
          <div class="field-label">
            Attention Hub Briefing ({{ testResult.publish_attention ? `${testResult.severity || 'info'}` : 'Would Not Publish' }})
          </div>
          <div>{{ testResult.butler_summary || '—' }}</div>
        </div>
        <div v-if="testResult.details_html" class="test-block">
          <div class="field-label">Rendered HTML Preview (briefing-minion)</div>
          <div class="briefing-preview-html" v-html="testResult.details_html" />
        </div>
        <div class="test-block">
          <div class="field-label">Memory Candidate (for memory-agent)</div>
          <div>{{ testResult.memory_candidate || 'None (ephemeral only)' }}</div>
        </div>
        <div v-if="testResult.fetched_preview" class="test-block">
          <div class="field-label">Fetched Integration Preview</div>
          <pre class="mono preview-pre">{{ testResult.fetched_preview }}</pre>
        </div>
      </div>
      <template #footer>
        <BaseButton @click="testModalOpen = false">Close</BaseButton>
        <BaseButton
          v-if="testingScout && testResult?.dry_run"
          variant="primary"
          :loading="testRunning"
          @click="runScoutTest(testingScout, false)"
        >
          <Play :size="13" />
          Run Live Now
        </BaseButton>
      </template>
    </BaseModal>

    <!-- RUN HISTORY MODAL -->
    <BaseModal
      :open="historyModalOpen"
      :title="historyScout ? `Run History: ${historyScout.name}` : 'Run History'"
      @close="historyModalOpen = false"
    >
      <div v-if="historyLoading" class="empty-sub">Loading runs…</div>
      <div v-else-if="historyRuns.length === 0" class="empty-sub">No runs recorded yet.</div>
      <div v-else class="stack history-list">
        <div v-for="r in historyRuns" :key="r.id" class="history-item">
          <div class="row-between">
            <BaseBadge :tone="r.status === 'error' ? 'danger' : r.status === 'unchanged' ? 'neutral' : 'online'">
              {{ r.status }}
            </BaseBadge>
            <span class="mono id-label">{{ r.started_at.slice(0, 19).replace('T', ' ') }} · {{ r.duration_ms }}ms</span>
          </div>
          <div class="sched-msg">{{ r.summary }}</div>
          <div class="row id-label">
            <span v-if="r.butler_notified">Butler notified</span>
            <span v-if="r.memory_submitted">· Memory synced</span>
            <span v-if="r.error" class="err-text">· {{ r.error }}</span>
          </div>
        </div>
      </div>
      <template #footer>
        <BaseButton @click="historyModalOpen = false">Close</BaseButton>
      </template>
    </BaseModal>

    <!-- DELETE SCOUT MODAL -->
    <BaseModal
      :open="deleteScoutTarget !== null"
      title="Delete Scout"
      @close="deleteScoutTarget = null"
    >
      <p class="empty-sub">
        Remove <strong>{{ deleteScoutTarget?.name }}</strong> and its house in Scout Town?
      </p>
      <template #footer>
        <BaseButton @click="deleteScoutTarget = null">Cancel</BaseButton>
        <BaseButton variant="danger" @click="confirmDeleteScout">Delete</BaseButton>
      </template>
    </BaseModal>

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
          label="Note (optional)"
          placeholder="Details shown when it fires"
        />
      </form>
      <template #footer>
        <BaseButton @click="createScheduleOpen = false">Cancel</BaseButton>
        <BaseButton variant="primary" :loading="savingSchedule" @click="createSchedule">
          Create
        </BaseButton>
      </template>
    </BaseModal>

    <!-- DELETE REMINDER MODAL -->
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

.scout-actions {
  margin-top: var(--space-1);
}

.id-label {
  font-size: var(--text-2xs);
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

.scout-form {
  max-height: 70vh;
  overflow-y: auto;
  padding-right: 4px;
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

select.field-input {
  height: var(--control-h-md);
  padding: 0 28px 0 10px;
}

.preset-row {
  gap: var(--space-1);
  flex-wrap: wrap;
}

.preset-chip {
  font-size: var(--text-2xs);
  padding: 2px 7px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-secondary);
  cursor: pointer;
}

.two-col {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--space-2);
}

.toggle-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.check-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--text-sm);
  color: var(--text-secondary);
}

.time-in {
  width: 105px;
}

.test-block {
  padding: var(--space-2);
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  font-size: var(--text-sm);
}

.test-block.err {
  border-color: var(--status-danger);
  color: var(--status-danger);
}

.preview-pre {
  margin: 4px 0 0;
  white-space: pre-wrap;
  max-height: 160px;
  overflow-y: auto;
  font-size: 12px;
}

.history-list {
  max-height: 55vh;
  overflow-y: auto;
}

.history-item {
  padding: var(--space-2);
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.err-text {
  color: var(--status-danger);
}

.wizard-stepper {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 6px;
  margin-bottom: 14px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--border-subtle);
}

.wizard-step {
  padding: 7px 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-secondary);
  font-size: var(--text-xs);
  font-weight: 500;
  cursor: pointer;
  text-align: center;
  transition: background var(--transition-fast), border-color var(--transition-fast), color var(--transition-fast);
}

.wizard-step.active {
  background: var(--accent-soft);
  color: var(--accent-primary);
  border-color: color-mix(in srgb, var(--accent-primary) 55%, transparent);
  font-weight: 600;
}

.wizard-step.done {
  color: var(--text-primary);
  border-color: var(--border-strong);
}

.preset-chip.active {
  background: var(--accent-soft);
  color: var(--accent-primary);
  border-color: color-mix(in srgb, var(--accent-primary) 50%, transparent);
}

.bot-chip-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.bot-chip {
  padding: 4px 8px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
}

.briefing-preview-html {
  font-size: var(--text-xs);
  line-height: 1.5;
  max-height: 240px;
  overflow-y: auto;
  padding: 8px 10px;
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
}

.spin {
  animation: spin 1s linear infinite;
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

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
