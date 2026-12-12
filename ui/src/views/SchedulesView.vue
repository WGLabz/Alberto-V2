<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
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
  cron_expr?: string;
  run_at?: string;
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
  fetched_preview: string;
  diff_changed: boolean;
  quiet_hours_active?: boolean;
  notify_butler: boolean;
  butler_summary: string;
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
const generatingSoul = ref(false);

const sName = ref('');
const sCron = ref('0 2 * * *');
const sTargetBot = ref('');
const sFetchPrompt = ref('Provide a concise current status and inventory summary.');
const sAnalysisPrompt = ref(
  'Analyze the fetched data. Alert Butler only if action is needed. Extract durable personal facts (devices, rooms, preferences, projects) for Memory.',
);
const sSoulMd = ref('');
const sDiffOnly = ref(true);
const sEnabled = ref(true);
const sQuietEnabled = ref(true);
const sQuietStart = ref('22:00');
const sQuietEnd = ref('07:00');
const sEndpointId = ref('');
const sModelName = ref('');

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
      (a) => a.role !== 'master' && a.category !== 'minion' && a.category !== 'scout',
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
    schedules.value = res.items ?? [];
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    loadingSchedules.value = false;
  }
}

function openCreateScout() {
  editingScoutId.value = null;
  sName.value = '';
  sCron.value = '0 2 * * *';
  sTargetBot.value = integrationBots.value[0]?.id ?? '';
  sFetchPrompt.value = 'Provide a concise current status and inventory summary.';
  sAnalysisPrompt.value =
    'Analyze the fetched data. Alert Butler only if action is needed. Extract durable personal facts (devices, rooms, preferences, projects) for Memory.';
  sSoulMd.value = '';
  sDiffOnly.value = true;
  sEnabled.value = true;
  sQuietEnabled.value = true;
  sQuietStart.value = '22:00';
  sQuietEnd.value = '07:00';
  sEndpointId.value = '';
  sModelName.value = '';
  scoutModalOpen.value = true;
}

function openEditScout(scout: ScoutRow) {
  editingScoutId.value = scout.id;
  sName.value = scout.name;
  sCron.value = scout.cron_expr || '0 2 * * *';
  sTargetBot.value = scout.target_integration_bot_id;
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
  scoutModalOpen.value = true;
}

async function generatePersonalityWithButler() {
  if (!sName.value.trim()) {
    ui.showToast('Enter a unique Scout name first', 'danger');
    return;
  }
  generatingSoul.value = true;
  try {
    const res = await request<{ soul_md: string }>('/api/v1/scouts/generate-soul', {
      method: 'POST',
      body: JSON.stringify({
        name: sName.value.trim(),
        target_integration_bot_id: sTargetBot.value.trim(),
        prompt: sAnalysisPrompt.value.trim(),
      }),
    });
    sSoulMd.value = res.soul_md;
    ui.showToast('Master Butler drafted a personality for this Scout', 'success');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    generatingSoul.value = false;
  }
}

async function saveScout() {
  if (!sName.value.trim() || !sTargetBot.value.trim() || !sCron.value.trim()) {
    ui.showToast('Unique name, cron expression, and target integration bot are required', 'danger');
    return;
  }
  savingScout.value = true;
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  const payload = {
    name: sName.value.trim(),
    cron_expr: sCron.value.trim(),
    timezone: tz,
    target_integration_bot_id: sTargetBot.value.trim(),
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

async function createSchedule() {
  if (!schedTitle.value.trim() || !schedMessage.value.trim()) {
    ui.showToast('Title and prompt/notification are required', 'danger');
    return;
  }
  savingSchedule.value = true;
  try {
    await request('/api/v1/schedules', {
      method: 'POST',
      idempotent: true,
      body: JSON.stringify({
        title: schedTitle.value.trim(),
        schedule_kind: 'cron',
        cron_expr: schedCron.value.trim(),
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC',
        action_mode: 'deterministic_notify',
        prompt_or_message: schedMessage.value.trim(),
      }),
    });
    schedTitle.value = '';
    schedCron.value = '0 9 * * *';
    schedMessage.value = '';
    createScheduleOpen.value = false;
    ui.showToast('Schedule created', 'success');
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

onMounted(() => void loadAll());
</script>

<template>
  <div class="schedules-page stack">
    <div class="page-header">
      <div>
        <div class="row">
          <h1 class="page-header-title">Scouts &amp; Schedules</h1>
          <BaseBadge tone="working">{{ scouts.length }} Scouts</BaseBadge>
          <BaseBadge tone="neutral">{{ schedules.length }} Jobs</BaseBadge>
        </div>
        <p class="page-header-sub">
          Non-chat periodic Scouts (living in Scout Town) and zero-token cron triggers.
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
          New Schedule
        </BaseButton>
      </div>
    </div>

    <div class="tab-bar row">
      <button
        class="tab-btn"
        :class="{ active: activeTab === 'scouts' }"
        @click="activeTab = 'scouts'"
      >
        <Compass :size="14" />
        Scouts ({{ scouts.length }})
      </button>
      <button
        class="tab-btn"
        :class="{ active: activeTab === 'schedules' }"
        @click="activeTab = 'schedules'"
      >
        <Clock :size="14" />
        Cron Jobs ({{ schedules.length }})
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
        <BaseCard v-for="sc in scouts" :key="sc.id" interactive>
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
              <span>Target: <code>{{ sc.target_integration_bot_id }}</code></span>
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

    <!-- SCHEDULES TAB -->
    <template v-else>
      <div v-if="loadingSchedules && schedules.length === 0" class="grid-auto">
        <div v-for="i in 3" :key="i" class="skeleton" style="height: 120px" />
      </div>

      <BaseCard v-else-if="schedules.length === 0" padding="lg">
        <div class="empty-state">
          <Clock :size="28" />
          <div class="empty-title">No scheduled jobs</div>
          <p class="empty-sub">
            Create a cron schedule for recurring reminders or automated checks.
          </p>
        </div>
      </BaseCard>

      <div v-else class="grid-auto">
        <BaseCard v-for="s in schedules" :key="s.id" interactive>
          <div class="sched-card">
            <div class="row-between">
              <span class="sched-title">{{ s.title }}</span>
              <BaseBadge :tone="s.status === 'active' ? 'online' : 'neutral'">
                {{ s.status }}
              </BaseBadge>
            </div>
            <div class="sched-meta">
              <code class="mono">{{ s.cron_expr || s.run_at || s.schedule_kind }}</code>
              <span>· {{ s.timezone }}</span>
            </div>
            <p class="sched-msg">{{ s.prompt_or_message }}</p>
            <div class="row-between">
              <span class="mono id-label">{{ s.id }}</span>
              <BaseButton size="sm" variant="ghost" @click="deleteScheduleTarget = s">
                <Trash2 :size="13" />
                Delete
              </BaseButton>
            </div>
          </div>
        </BaseCard>
      </div>
    </template>

    <!-- CREATE / EDIT SCOUT MODAL -->
    <BaseModal
      :open="scoutModalOpen"
      :title="editingScoutId ? 'Edit Scout' : 'Create Scout'"
      @close="scoutModalOpen = false"
    >
      <form class="stack scout-form" @submit.prevent="saveScout">
        <BaseInput
          v-model="sName"
          label="Unique Scout Name"
          placeholder="e.g., Home Sentry, Repo Watcher"
          required
        />

        <div class="field">
          <label class="field-label">Target Integration Bot</label>
          <select v-model="sTargetBot" class="field-input">
            <option value="" disabled>Select an integration bot…</option>
            <option v-for="b in integrationBots" :key="b.id" :value="b.id">
              {{ b.name }} ({{ b.id }})
            </option>
          </select>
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
          <input v-model="sCron" class="field-input mono" placeholder="0 2 * * *" required />
        </div>

        <div class="field">
          <label class="field-label">Fetch Prompt (sent to Integration Bot)</label>
          <textarea v-model="sFetchPrompt" rows="2" class="field-input" />
        </div>

        <div class="field">
          <label class="field-label">Analysis Prompt (prompt.md)</label>
          <textarea v-model="sAnalysisPrompt" rows="3" class="field-input" />
        </div>

        <div class="field">
          <div class="row-between">
            <label class="field-label">Personality (soul.md)</label>
            <BaseButton
              type="button"
              size="sm"
              :loading="generatingSoul"
              @click="generatePersonalityWithButler"
            >
              <Sparkles :size="13" />
              Generate with Butler
            </BaseButton>
          </div>
          <textarea
            v-model="sSoulMd"
            rows="5"
            class="field-input mono"
            placeholder="Leave blank for default, or click 'Generate with Butler'..."
          />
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
            placeholder="e.g., qwen3-8b"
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
            Quiet Hours (suppress non-urgent alerts)
          </label>
          <div v-if="sQuietEnabled" class="row">
            <input v-model="sQuietStart" type="time" class="field-input time-in" />
            <span>to</span>
            <input v-model="sQuietEnd" type="time" class="field-input time-in" />
          </div>
        </div>
      </form>
      <template #footer>
        <BaseButton @click="scoutModalOpen = false">Cancel</BaseButton>
        <BaseButton variant="primary" :loading="savingScout" @click="saveScout">
          {{ editingScoutId ? 'Save Changes' : 'Create Scout' }}
        </BaseButton>
      </template>
    </BaseModal>

    <!-- TEST / DRY-RUN MODAL -->
    <BaseModal
      :open="testModalOpen"
      :title="testingScout ? `Test Scout: ${testingScout.name}` : 'Test Scout'"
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
        <div class="test-block">
          <div class="field-label">
            Butler Alert ({{ testResult.notify_butler ? 'Would Notify' : 'No Alert' }})
          </div>
          <div>{{ testResult.butler_summary || '—' }}</div>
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

    <!-- CREATE SCHEDULE MODAL -->
    <BaseModal
      :open="createScheduleOpen"
      title="New Cron Schedule"
      @close="createScheduleOpen = false"
    >
      <form class="stack" @submit.prevent="createSchedule">
        <BaseInput v-model="schedTitle" label="Title" placeholder="Morning briefing" required />
        <BaseInput v-model="schedCron" label="Cron Expression" placeholder="0 9 * * *" required />
        <BaseInput
          v-model="schedMessage"
          label="Prompt / Notification"
          placeholder="Summarize today's calendar and open tasks"
          required
        />
      </form>
      <template #footer>
        <BaseButton @click="createScheduleOpen = false">Cancel</BaseButton>
        <BaseButton variant="primary" :loading="savingSchedule" @click="createSchedule">
          Create
        </BaseButton>
      </template>
    </BaseModal>

    <!-- DELETE SCHEDULE MODAL -->
    <BaseModal
      :open="deleteScheduleTarget !== null"
      title="Delete Schedule"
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
.tab-bar {
  gap: var(--space-2);
  border-bottom: 1px solid var(--border);
  padding-bottom: var(--space-2);
}

.tab-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  border-radius: var(--radius-sm);
  border: 1px solid transparent;
  background: transparent;
  color: var(--text-muted);
  font-size: var(--text-sm);
  cursor: pointer;
}

.tab-btn.active {
  background: var(--bg-elevated);
  border-color: var(--border);
  color: var(--text);
  font-weight: 600;
}

.sched-card {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.sched-title {
  font-size: var(--text-md);
  font-weight: 600;
}

.sched-meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  font-size: var(--text-xs);
  color: var(--text-muted);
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
  font-size: 11px;
  color: var(--text-muted);
}

.empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--space-2);
  text-align: center;
  padding: var(--space-5);
  color: var(--text-muted);
}

.empty-title {
  font-weight: 600;
  color: var(--text);
}

.empty-sub {
  margin: 0;
  font-size: var(--text-sm);
  color: var(--text-muted);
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
  padding: 7px 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--bg-surface);
  color: var(--text);
  font-size: var(--text-sm);
  font-family: inherit;
}

.preset-row {
  gap: 4px;
  flex-wrap: wrap;
}

.preset-chip {
  font-size: 11px;
  padding: 2px 7px;
  border-radius: 999px;
  border: 1px solid var(--border);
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
  border: 1px solid var(--border);
  font-size: var(--text-sm);
}

.test-block.err {
  border-color: var(--danger);
  color: var(--danger);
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
  border: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.err-text {
  color: var(--danger);
}

.spin {
  animation: spin 1s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
