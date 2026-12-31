<script setup lang="ts">
import { onMounted, ref } from 'vue';
import {
  AlertTriangle,
  ArrowRight,
  Bell,
  Bot,
  Brain,
  Clock,
  Compass,
  FlaskConical,
  History,
  Pause,
  Pencil,
  Play,
  Plus,
  RefreshCw,
  Sparkles,
  Trash2,
} from 'lucide-vue-next';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import BaseCard from '@/components/base/BaseCard.vue';
import BaseInput from '@/components/base/BaseInput.vue';
import BaseModal from '@/components/base/BaseModal.vue';
import { useApi } from '@/composables/useApi';
import { useUiStore } from '@/stores/ui';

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
  owner_user_id?: string | null;
  quiet_hours?: QuietHours | null;
  llm_endpoint_id?: string | null;
  model_name?: string | null;
  working_state_md?: string;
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

interface UserOption {
  id: string;
  display_name: string;
  username: string;
  role: string;
}

const { request } = useApi();
const ui = useUiStore();

// --- Scouts state ---
const scouts = ref<ScoutRow[]>([]);
const loadingScouts = ref(true);
const integrationBots = ref<AgentOption[]>([]);
const llmEndpoints = ref<EndpointOption[]>([]);
const users = ref<UserOption[]>([]);

const scoutModalOpen = ref(false);
const editingScoutId = ref<string | null>(null);
const savingScout = ref(false);
const togglingScoutId = ref<string | null>(null);
const scoutStep = ref<1 | 2 | 3 | 4>(1);

type SchedulePresetMode = 'hourly' | 'daily' | 'weekdays' | 'weekly' | 'custom';
const sScheduleMode = ref<SchedulePresetMode>('daily');
const sScheduleTime = ref('08:00');
const sScheduleWeekday = ref(1); // 0=Sun..6=Sat

const weekdayOptions = [
  { value: 1, label: 'Mon' },
  { value: 2, label: 'Tue' },
  { value: 3, label: 'Wed' },
  { value: 4, label: 'Thu' },
  { value: 5, label: 'Fri' },
  { value: 6, label: 'Sat' },
  { value: 0, label: 'Sun' },
];

function syncBuilderFromCron(expr: string) {
  const parts = expr.trim().split(/\s+/);
  if (parts.length !== 5) {
    sScheduleMode.value = 'custom';
    return;
  }
  const [m, h, dom, mon, dow] = parts;
  if (dom !== '*' || mon !== '*') {
    sScheduleMode.value = 'custom';
    return;
  }
  if (m === '0' && h === '*' && dow === '*') {
    sScheduleMode.value = 'hourly';
    return;
  }
  if (/^\d{1,2}$/.test(m) && /^\d{1,2}$/.test(h)) {
    const mm = m.padStart(2, '0');
    const hh = h.padStart(2, '0');
    sScheduleTime.value = `${hh}:${mm}`;
    if (dow === '*') {
      sScheduleMode.value = 'daily';
      return;
    }
    if (dow === '1-5') {
      sScheduleMode.value = 'weekdays';
      return;
    }
    if (/^[0-6]$/.test(dow)) {
      sScheduleMode.value = 'weekly';
      sScheduleWeekday.value = Number(dow);
      return;
    }
  }
  sScheduleMode.value = 'custom';
}

function applyScheduleBuilder() {
  if (sScheduleMode.value === 'custom') return;
  if (sScheduleMode.value === 'hourly') {
    sCron.value = '0 * * * *';
    return;
  }
  const [hhRaw, mmRaw] = (sScheduleTime.value || '08:00').split(':');
  const hh = Math.min(23, Math.max(0, Number(hhRaw) || 0));
  const mm = Math.min(59, Math.max(0, Number(mmRaw) || 0));
  if (sScheduleMode.value === 'daily') {
    sCron.value = `${mm} ${hh} * * *`;
  } else if (sScheduleMode.value === 'weekdays') {
    sCron.value = `${mm} ${hh} * * 1-5`;
  } else if (sScheduleMode.value === 'weekly') {
    sCron.value = `${mm} ${hh} * * ${sScheduleWeekday.value}`;
  }
}

function setScheduleMode(mode: SchedulePresetMode) {
  sScheduleMode.value = mode;
  applyScheduleBuilder();
}

function formatCronHuman(expr?: string): string {
  const clean = (expr || '').trim();
  if (!clean) return 'No schedule';
  const parts = clean.split(/\s+/);
  if (parts.length !== 5) return clean;
  const [m, h, dom, mon, dow] = parts;
  if (dom === '*' && mon === '*') {
    if (m === '0' && h === '*' && dow === '*') return 'Every hour';
    if (m === '0' && h.startsWith('*/') && dow === '*') return `Every ${h.slice(2)}h`;
    if (/^\d{1,2}$/.test(m) && /^\d{1,2}$/.test(h)) {
      const t = `${h.padStart(2, '0')}:${m.padStart(2, '0')}`;
      if (dow === '*') return `Daily at ${t}`;
      if (dow === '1-5') return `Weekdays at ${t}`;
      const dayName = weekdayOptions.find((d) => String(d.value) === dow)?.label;
      if (dayName) return `Weekly ${dayName} at ${t}`;
    }
  }
  return clean;
}

function formatRelativeTime(iso?: string | null, prefix = ''): string {
  if (!iso) return '';
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return '';
  const diffSec = Math.round((ts - Date.now()) / 1000);
  const abs = Math.abs(diffSec);
  let text = '';
  if (abs < 60) text = `${abs}s`;
  else if (abs < 3600) text = `${Math.round(abs / 60)}m`;
  else if (abs < 86400) text = `${Math.round(abs / 3600)}h`;
  else text = `${Math.round(abs / 86400)}d`;
  const rel = diffSec >= 0 ? `in ${text}` : `${text} ago`;
  return prefix ? `${prefix} ${rel}` : rel;
}

function userDisplayName(userId?: string | null): string {
  if (!userId) return 'Default owner';
  const match = users.value.find((u) => u.id === userId);
  return match ? match.display_name : userId;
}

function lastRunBadge(status?: string): { tone: 'online' | 'neutral' | 'danger' | 'working'; label: string } | null {
  if (!status) return null;
  if (status === 'error') return { tone: 'danger', label: 'Failed' };
  if (status === 'dry_run') return { tone: 'neutral', label: 'Dry run' };
  if (status === 'skipped' || status === 'unchanged') return { tone: 'neutral', label: 'No changes' };
  if (status === 'alerted' || status === 'ok') return { tone: 'online', label: status === 'alerted' ? 'Alerted' : 'OK' };
  return { tone: 'working', label: status };
}

function goToScoutStep(target: 1 | 2 | 3 | 4) {
  if (target > 1 && !sName.value.trim()) {
    ui.showToast('Enter a unique Scout name first', 'danger');
    return;
  }
  if (target > 1 && !sCron.value.trim()) {
    ui.showToast('Set a schedule first', 'danger');
    return;
  }
  if (target > 2 && sRoutingMode.value === 'pinned' && sPinnedBotIds.value.length === 0) {
    ui.showToast('Select at least one bot or switch routing to Auto', 'danger');
    return;
  }
  scoutStep.value = target;
}

async function toggleScoutEnabled(sc: ScoutRow) {
  togglingScoutId.value = sc.id;
  try {
    const updated = await request<ScoutRow>(`/api/v1/scouts/${encodeURIComponent(sc.id)}`, {
      method: 'PUT',
      body: JSON.stringify({ enabled: !sc.enabled }),
    });
    scouts.value = scouts.value.map((row) => (row.id === sc.id ? updated : row));
    ui.showToast(`${sc.name} ${updated.enabled ? 'resumed' : 'paused'}`, 'success');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    togglingScoutId.value = null;
  }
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
const sWorkingState = ref('');
const sDiffOnly = ref(true);
const sEnabled = ref(true);
const sQuietEnabled = ref(true);
const sQuietStart = ref('22:00');
const sQuietEnd = ref('07:00');
const sEndpointId = ref('');
const sModelName = ref('');
const sOwnerUserId = ref('');
const sTimezone = ref(Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Kolkata');

const commonTimezones = [
  'Asia/Kolkata',
  'UTC',
  'America/New_York',
  'America/Chicago',
  'America/Los_Angeles',
  'Europe/London',
  'Europe/Berlin',
  'Asia/Singapore',
  'Asia/Tokyo',
  'Australia/Sydney',
];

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
  syncBuilderFromCron(p.cron);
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
  if (mode === 'deep') return 'Deep';
  if (mode === 'butler') return 'Balanced';
  return 'Fast';
}

function scoutRoutingLabel(sc: ScoutRow): string {
  const ids = sc.target_bot_ids && sc.target_bot_ids.length > 0
    ? sc.target_bot_ids
    : (sc.target_integration_bot_id ? [sc.target_integration_bot_id] : []);
  if (ids.length === 0) return 'Auto (1–3 bots)';
  return ids
    .map((id) => integrationBots.value.find((b) => b.id === id)?.name || id)
    .join(', ');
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

const loading = loadingScouts;

async function loadAll() {
  await Promise.all([loadScouts(), loadOptions()]);
}

async function loadOptions() {
  try {
    const [agentsRes, epsRes, usersRes] = await Promise.all([
      request<{ items: AgentOption[] }>('/api/v1/agents'),
      request<{ items: EndpointOption[] }>('/api/v1/llm-endpoints'),
      request<{ items: UserOption[] }>('/api/v1/users').catch(() => ({ items: [] })),
    ]);
    integrationBots.value = (agentsRes.items ?? []).filter(
      (a) =>
        a.role !== 'master' &&
        a.category !== 'minion' &&
        a.category !== 'scout' &&
        a.category !== 'soul_planner',
    );
    llmEndpoints.value = (epsRes.items ?? []).filter((e) => e.enabled);
    users.value = usersRes.items ?? [];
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
  sOwnerUserId.value = users.value[0]?.id || '';
  sTimezone.value = Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Kolkata';
  syncBuilderFromCron(sCron.value);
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
  sWorkingState.value = scout.working_state_md || '';
  sDiffOnly.value = scout.diff_only;
  sEnabled.value = scout.enabled;
  sQuietEnabled.value = Boolean(scout.quiet_hours?.enabled);
  sQuietStart.value = scout.quiet_hours?.start || '22:00';
  sQuietEnd.value = scout.quiet_hours?.end || '07:00';
  sEndpointId.value = scout.llm_endpoint_id || '';
  sModelName.value = scout.model_name || '';
  sOwnerUserId.value = scout.owner_user_id || '';
  sTimezone.value = scout.timezone || Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Kolkata';
  syncBuilderFromCron(sCron.value);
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
  const tz = sTimezone.value || Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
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
    owner_user_id: sOwnerUserId.value || null,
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
        body: JSON.stringify({
          ...payload,
          working_state_md: sWorkingState.value,
        }),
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

onMounted(() => {
  void loadAll();
});
</script>

<template>
  <div class="schedules-page stack">
    <div class="page-header">
      <div>
        <div class="row">
          <h1 class="page-header-title">Workflows</h1>
          <BaseBadge tone="working">{{ scouts.length }} Scouts</BaseBadge>
        </div>
        <p class="page-header-sub">
          Autonomous periodic Scouts living in Scout Town that monitor bots, publish briefings, and sync memory.
        </p>
      </div>
      <div class="row">
        <BaseButton size="sm" :loading="loading" @click="loadAll">
          <RefreshCw :size="14" />
          Refresh
        </BaseButton>
        <BaseButton variant="primary" size="sm" @click="openCreateScout">
          <Plus :size="14" />
          New Scout
        </BaseButton>
      </div>
    </div>

    <!-- SCOUTS LIST -->
    <template v-if="true">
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
                <BaseBadge v-if="lastRunBadge(sc.last_run_status)" :tone="lastRunBadge(sc.last_run_status)!.tone">
                  {{ lastRunBadge(sc.last_run_status)!.label }}
                </BaseBadge>
                <button
                  type="button"
                  class="status-toggle-btn"
                  :class="{ active: sc.enabled }"
                  :disabled="togglingScoutId === sc.id"
                  :title="sc.enabled ? 'Pause Scout' : 'Resume Scout'"
                  @click="toggleScoutEnabled(sc)"
                >
                  <Pause v-if="sc.enabled" :size="11" />
                  <Play v-else :size="11" />
                  {{ sc.enabled ? 'Active' : 'Paused' }}
                </button>
              </div>
            </div>

            <div class="mini-pipeline">
              <span class="mini-node" :title="sc.cron_expr">
                <Clock :size="11" />
                {{ formatCronHuman(sc.cron_expr) }}
              </span>
              <ArrowRight :size="11" class="mini-arrow" />
              <span class="mini-node">
                <Bot :size="11" />
                {{ scoutRoutingLabel(sc) }}
              </span>
              <ArrowRight :size="11" class="mini-arrow" />
              <span class="mini-node">
                <Brain :size="11" />
                {{ thinkingModeLabel(sc.thinking_mode) }}<template v-if="sc.diff_only"> · Diff</template>
              </span>
              <ArrowRight :size="11" class="mini-arrow" />
              <span class="mini-node">
                <Bell :size="11" />
                {{ sc.quiet_hours?.enabled ? `Quiet ${sc.quiet_hours.start}–${sc.quiet_hours.end}` : 'Alert' }}
              </span>
            </div>

            <div class="sched-meta">
              <span v-if="sc.next_run_at" :title="new Date(sc.next_run_at).toLocaleString()">
                {{ formatRelativeTime(sc.next_run_at, 'Next') }}
              </span>
              <span v-if="sc.last_run_at" :title="new Date(sc.last_run_at).toLocaleString()">
                · {{ formatRelativeTime(sc.last_run_at, 'Last') }}
              </span>
              <span v-if="users.length > 0 && sc.owner_user_id">
                · {{ userDisplayName(sc.owner_user_id) }}
              </span>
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

    <!-- CREATE / EDIT SCOUT MODAL (3-Step Wizard) -->
    <BaseModal
      :open="scoutModalOpen"
      :title="editingScoutId ? 'Edit Scout' : 'Create Scout'"
      size="lg"
      @close="scoutModalOpen = false"
    >
      <!-- Visual Clickable Pipeline Flow -->
      <div class="pipeline-strip" role="tablist" aria-label="Scout workflow pipeline">
        <button
          type="button"
          class="pipeline-node"
          :class="{ active: scoutStep === 1, done: scoutStep > 1 }"
          @click="goToScoutStep(1)"
        >
          <span class="pipeline-node-head"><Clock :size="13" /> 1. Trigger</span>
          <span class="pipeline-node-sub">{{ formatCronHuman(sCron) }}</span>
        </button>
        <ArrowRight :size="14" class="pipeline-arrow" />
        <button
          type="button"
          class="pipeline-node"
          :class="{ active: scoutStep === 2, done: scoutStep > 2 }"
          @click="goToScoutStep(2)"
        >
          <span class="pipeline-node-head"><Bot :size="13" /> 2. Bots &amp; User</span>
          <span class="pipeline-node-sub">
            {{ sRoutingMode === 'auto' ? 'Auto (1–3 bots)' : `${sPinnedBotIds.length} pinned` }}
          </span>
        </button>
        <ArrowRight :size="14" class="pipeline-arrow" />
        <button
          type="button"
          class="pipeline-node"
          :class="{ active: scoutStep === 3, done: scoutStep > 3 }"
          @click="goToScoutStep(3)"
        >
          <span class="pipeline-node-head"><Brain :size="13" /> 3. Analyze</span>
          <span class="pipeline-node-sub">
            {{ thinkingModeLabel(sThinkingMode) }}{{ sDiffOnly ? ' · Diff-only' : '' }}
          </span>
        </button>
        <ArrowRight :size="14" class="pipeline-arrow" />
        <button
          type="button"
          class="pipeline-node"
          :class="{ active: scoutStep === 4 }"
          @click="goToScoutStep(4)"
        >
          <span class="pipeline-node-head"><Bell :size="13" /> 4. Alert Rules</span>
          <span class="pipeline-node-sub">
            {{ sQuietEnabled ? `Quiet ${sQuietStart}–${sQuietEnd}` : 'Always notify' }}
          </span>
        </button>
      </div>

      <form class="stack scout-form" @submit.prevent="saveScout">
        <!-- STAGE 1: TRIGGER & NAME -->
        <template v-if="scoutStep === 1">
          <div v-if="!editingScoutId" class="field">
            <label class="field-label">Quick Start Presets</label>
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
            label="Scout Name"
            placeholder="e.g., Morning Briefing, Critical Emails"
            required
          />

          <div class="field">
            <label class="field-label">When to Run</label>
            <div class="row preset-row" style="flex-wrap: wrap">
              <button
                v-for="mode in (['hourly', 'daily', 'weekdays', 'weekly', 'custom'] as const)"
                :key="mode"
                type="button"
                class="preset-chip"
                :class="{ active: sScheduleMode === mode }"
                @click="setScheduleMode(mode)"
              >
                {{ mode.charAt(0).toUpperCase() + mode.slice(1) }}
              </button>
            </div>
            <div v-if="sScheduleMode === 'daily' || sScheduleMode === 'weekdays' || sScheduleMode === 'weekly'" class="row" style="margin-top: 6px; flex-wrap: wrap">
              <input v-model="sScheduleTime" type="time" class="field-input time-in" @change="applyScheduleBuilder" />
              <select v-if="sScheduleMode === 'weekly'" v-model.number="sScheduleWeekday" class="field-input" style="width: auto" @change="applyScheduleBuilder">
                <option v-for="d in weekdayOptions" :key="d.value" :value="d.value">{{ d.label }}</option>
              </select>
            </div>
            <div v-if="sScheduleMode === 'custom'" style="margin-top: 6px">
              <input v-model="sCron" class="field-input mono" placeholder="0 8 * * *" required />
            </div>
            <div class="row" style="margin-top: 6px; gap: 8px; flex-wrap: wrap">
              <label class="id-label" style="white-space: nowrap">Timezone</label>
              <select v-model="sTimezone" class="field-input" style="width: auto; min-width: 180px">
                <option v-if="!commonTimezones.includes(sTimezone)" :value="sTimezone">{{ sTimezone }}</option>
                <option v-for="tz in commonTimezones" :key="tz" :value="tz">{{ tz }}</option>
              </select>
            </div>
            <div class="sched-preview">
              Runs: <strong>{{ formatCronHuman(sCron) }}</strong> ({{ sTimezone }})
              <code class="mono" style="margin-left: 8px; opacity: 0.7">{{ sCron }}</code>
            </div>
          </div>
        </template>

        <!-- STAGE 2: BOTS, USER & FETCH -->
        <template v-else-if="scoutStep === 2">
          <div class="field">
            <div class="row-between">
              <label class="field-label">Which Bots to Query</label>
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
              Automatically picks 1–3 matching specialist bots on each run.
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

          <div v-if="users.length > 0" class="field">
            <label class="field-label">Run As User (Calendar / Email / Memory context)</label>
            <select v-model="sOwnerUserId" class="field-input">
              <option value="">Default (current owner)</option>
              <option v-for="u in users" :key="u.id" :value="u.id">
                {{ u.display_name }} ({{ u.role }})
              </option>
            </select>
          </div>

          <div class="field">
            <label class="field-label">What to Check (sent to matching bot(s))</label>
            <textarea v-model="sFetchPrompt" rows="3" class="field-input" />
          </div>
        </template>

        <!-- STAGE 3: ANALYZE & DIFF -->
        <template v-else-if="scoutStep === 3">
          <div class="field">
            <div class="row-between">
              <label class="field-label">What Matters &amp; When to Alert</label>
              <BaseButton
                type="button"
                size="sm"
                variant="secondary"
                :loading="analyzingPrompt"
                @click="analyzeDraftPrompt"
              >
                <Sparkles :size="13" />
                Analyze &amp; Refine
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

          <div class="field">
            <label class="field-label">Reasoning Speed</label>
            <select v-model="sThinkingMode" class="field-input">
              <option value="fast">Fast (default — lowest local LLM load)</option>
              <option value="butler">Balanced (Bots fast, analysis thinks)</option>
              <option value="deep">Deep (Bots + analysis both think)</option>
            </select>
          </div>

          <label class="check-label">
            <input v-model="sDiffOnly" type="checkbox" />
            Diff-only (skip analysis &amp; alerts when fetched data is unchanged)
          </label>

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
        </template>

        <!-- STAGE 4: ALERT RULES & SUMMARY -->
        <template v-else>
          <label class="check-label">
            <input v-model="sEnabled" type="checkbox" />
            Enabled (runs automatically on schedule)
          </label>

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

          <div v-if="editingScoutId" class="field">
            <div class="row-between">
              <label class="field-label">Working State (cross-run notebook, max 1500 chars)</label>
              <BaseButton
                v-if="sWorkingState.trim()"
                type="button"
                size="sm"
                @click="sWorkingState = ''"
              >
                Clear State
              </BaseButton>
            </div>
            <textarea
              v-model="sWorkingState"
              class="field-input"
              rows="4"
              maxlength="1500"
              placeholder="Tracks baselines, seen alerts, or pending checks across runs..."
            />
          </div>

          <div class="field">
            <div class="row-between">
              <label class="field-label">Personality</label>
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
              Scout personalities are managed in <strong>Agents &amp; Souls</strong>.
            </p>
          </div>
        </template>
      </form>
      <template #footer>
        <BaseButton v-if="scoutStep === 1" @click="scoutModalOpen = false">Cancel</BaseButton>
        <BaseButton v-else @click="scoutStep = (scoutStep - 1) as 1 | 2 | 3">Back</BaseButton>

        <BaseButton
          v-if="scoutStep < 4"
          variant="primary"
          @click="goToScoutStep((scoutStep + 1) as 2 | 3 | 4)"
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
          <div class="run-stage-row">
            <span class="stage-pill" :class="r.status === 'error' ? 'bad' : 'ok'">Fetch</span>
            <ArrowRight :size="10" class="mini-arrow" />
            <span class="stage-pill" :class="r.diff_changed ? 'ok' : 'skip'">
              {{ r.diff_changed ? 'Changed' : 'Unchanged' }}
            </span>
            <ArrowRight :size="10" class="mini-arrow" />
            <span class="stage-pill" :class="r.status === 'error' ? 'bad' : r.status === 'unchanged' ? 'skip' : 'ok'">
              Analyze
            </span>
            <ArrowRight :size="10" class="mini-arrow" />
            <span class="stage-pill" :class="r.butler_notified ? 'ok' : 'skip'">
              {{ r.butler_notified ? 'Alerted' : 'Quiet' }}
            </span>
            <ArrowRight :size="10" class="mini-arrow" />
            <span class="stage-pill" :class="r.memory_submitted ? 'ok' : 'skip'">
              {{ r.memory_submitted ? 'Memory' : 'No mem' }}
            </span>
          </div>
          <div v-if="r.error" class="err-text id-label">{{ r.error }}</div>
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

.pipeline-strip {
  display: grid;
  grid-template-columns: 1fr auto 1fr auto 1fr auto 1fr;
  align-items: center;
  gap: 6px;
  margin-bottom: 16px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--border-subtle);
}

.pipeline-node {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 3px;
  padding: 8px 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-secondary);
  cursor: pointer;
  text-align: left;
  min-width: 0;
  transition: background var(--transition-fast), border-color var(--transition-fast), color var(--transition-fast);
}

.pipeline-node:hover {
  border-color: var(--border-strong);
  color: var(--text-primary);
}

.pipeline-node.active {
  background: var(--accent-soft);
  color: var(--accent-primary);
  border-color: color-mix(in srgb, var(--accent-primary) 55%, transparent);
}

.pipeline-node.done {
  color: var(--text-primary);
  border-color: var(--border-strong);
}

.pipeline-node-head {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: var(--text-xs);
  font-weight: 600;
  white-space: nowrap;
}

.pipeline-node-sub {
  font-size: 11px;
  color: var(--text-secondary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 100%;
}

.pipeline-arrow {
  color: var(--text-secondary);
  opacity: 0.55;
  flex-shrink: 0;
}

.mini-pipeline {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  padding: 7px 9px;
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
}

.mini-node {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 11px;
  color: var(--text-primary);
  white-space: nowrap;
}

.mini-arrow {
  color: var(--text-secondary);
  opacity: 0.5;
  flex-shrink: 0;
}

.status-toggle-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px var(--space-2);
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-secondary);
  font-family: inherit;
  font-size: var(--text-xs);
  font-weight: 500;
  line-height: inherit;
  cursor: pointer;
  transition: background var(--transition-fast), color var(--transition-fast), border-color var(--transition-fast);
}

.status-toggle-btn.active {
  color: var(--status-online);
  border-color: color-mix(in srgb, var(--status-online) 35%, transparent);
  background: color-mix(in srgb, var(--status-online) 12%, transparent);
}

.status-toggle-btn:disabled {
  opacity: 0.6;
  cursor: wait;
}

.sched-preview {
  margin-top: 6px;
  font-size: var(--text-xs);
  color: var(--text-secondary);
}

.run-stage-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
  margin-top: 2px;
}

.stage-pill {
  padding: 1px 6px;
  border-radius: 999px;
  font-size: 10px;
  font-weight: 600;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-secondary);
}

.stage-pill.ok {
  color: var(--status-online);
  border-color: color-mix(in srgb, var(--status-online) 35%, transparent);
  background: color-mix(in srgb, var(--status-online) 10%, transparent);
}

.stage-pill.bad {
  color: var(--status-danger);
  border-color: color-mix(in srgb, var(--status-danger) 35%, transparent);
  background: color-mix(in srgb, var(--status-danger) 10%, transparent);
}

.stage-pill.skip {
  opacity: 0.7;
}

@media (max-width: 720px) {
  .pipeline-strip {
    grid-template-columns: 1fr;
  }
  .pipeline-arrow {
    display: none;
  }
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

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
