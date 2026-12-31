<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import { CheckCircle2, Eye, Play, PowerOff, RefreshCw, RotateCcw, Sparkles } from 'lucide-vue-next';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import BaseCard from '@/components/base/BaseCard.vue';
import BaseModal from '@/components/base/BaseModal.vue';
import HarvestRunDrawer from './HarvestRunDrawer.vue';
import { useHarvest, type HarvestRecipeRow } from '@/composables/useHarvest';
import { useVillageWs } from '@/composables/useVillageWs';
import { useUiStore } from '@/stores/ui';

const ui = useUiStore();
const ws = useVillageWs();
const harvest = useHarvest();
const statusFilter = ref('');
const drawerOpen = ref(false);
const showLiveLog = ref(true);
const togglingRecipeId = ref<string | null>(null);
const bulkConfirmAction = ref<'enable' | 'disable' | null>(null);
const bulkPending = ref(false);
const rebuildConfirmOpen = ref(false);

interface LiveLogEntry {
  run_id: string;
  seq: number;
  ts: string;
  stage: string;
  status: string;
  label: string;
  counts?: Record<string, unknown> | null;
}

const liveLogEntries = computed<LiveLogEntry[]>(() => {
  const all = ws.events.value
    .filter((e) => e.type === 'harvest.run_progress')
    .map((e) => {
      const d = e.data as {
        run_id?: string;
        seq?: number;
        stage?: string;
        status?: string;
        tool_name?: string | null;
        agent_id?: string | null;
        counts?: Record<string, unknown> | null;
      };
      const label = [d.agent_id, d.tool_name].filter(Boolean).join('.') || String(d.stage ?? '');
      return {
        run_id: String(d.run_id ?? ''),
        seq: Number(d.seq ?? 0),
        ts: String(e.ts ?? ''),
        stage: String(d.stage ?? ''),
        status: String(d.status ?? 'ok'),
        label,
        counts: d.counts ?? null,
      };
    })
    .filter((x) => Boolean(x.run_id));
  if (!all.length) return [];
  const latestRunId = all[0].run_id;
  return all
    .filter((x) => x.run_id === latestRunId)
    .sort((a, b) => a.seq - b.seq);
});

const liveProgress = computed(() =>
  liveLogEntries.value.length ? liveLogEntries.value[liveLogEntries.value.length - 1] : null,
);

const STAGE_PROGRESS: Record<string, number> = {
  schedule: 5,
  wake: 15,
  call: 35,
  paginate: 45,
  delta: 60,
  enrich: 70,
  merge: 80,
  minion: 90,
  publish: 98,
  finalize: 100,
};

const hasSyncingRun = computed(() =>
  harvest.runs.value.some((r) => isSyncingMemory(r)),
);

const liveProgressPct = computed(() => {
  if (!liveProgress.value) return 0;
  const isActive = Boolean(
    harvest.triggeringMode.value || harvest.status.value?.is_running || hasSyncingRun.value,
  );
  if (!isActive) return 100;
  return STAGE_PROGRESS[liveProgress.value.stage] ?? 25;
});

function isSyncingMemory(r: {
  run_id: string;
  minion_calls: number;
  memory_decision?: string | null;
  status: string;
  finished_at?: string | null;
}): boolean {
  const latestId = harvest.runs.value[0]?.run_id;
  if (!latestId || r.run_id !== latestId) return false;
  if (!(r.minion_calls > 0 && !r.memory_decision && (r.status === 'ok' || r.status === 'partial'))) {
    return false;
  }
  if (harvest.status.value?.is_running) return true;
  if (r.finished_at) {
    const ageMs = Date.now() - new Date(r.finished_at).getTime();
    if (!Number.isNaN(ageMs) && ageMs > 10 * 60 * 1000) return false;
  }
  return true;
}

function formatLocalDateTime(iso?: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

function formatLocalTime(iso?: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(11, 19);
  return d.toLocaleTimeString(undefined, {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

function formatCounts(counts?: Record<string, unknown> | null): string {
  if (!counts) return '';
  return Object.entries(counts)
    .map(([k, v]) => `${k}=${String(v)}`)
    .join(' ');
}

watch(
  () => liveProgress.value?.seq,
  () => {
    const st = liveProgress.value?.stage;
    if (st === 'publish' || st === 'finalize') {
      void harvest.refreshAll(statusFilter.value);
    }
  },
);

const integrationsSummary = computed(() => {
  const byAgent = new Map<
    string,
    { agent_id: string; total: number; active: number; failing: number; last_run: string | null }
  >();
  for (const r of harvest.recipes.value) {
    const cur = byAgent.get(r.agent_id) ?? {
      agent_id: r.agent_id,
      total: 0,
      active: 0,
      failing: 0,
      last_run: null,
    };
    cur.total += 1;
    if (r.enabled && r.status === 'active') cur.active += 1;
    if (r.status !== 'active') cur.failing += 1;
    if (r.last_run_at && (!cur.last_run || r.last_run_at > cur.last_run)) {
      cur.last_run = r.last_run_at;
    }
    byAgent.set(r.agent_id, cur);
  }
  return Array.from(byAgent.values());
});

async function refresh() {
  try {
    await harvest.refreshAll(statusFilter.value);
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function onTrigger(dryRun: boolean) {
  try {
    const res = await harvest.triggerRun(dryRun);
    ui.showToast(
      dryRun
        ? `Dry run finished (${String(res.status ?? 'ok')})`
        : `Harvest run finished (${String(res.status ?? 'ok')})`,
      'success',
    );
    await refresh();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function onToggleEnabled() {
  if (!harvest.status.value) return;
  try {
    await harvest.setEnabled(!harvest.status.value.enabled);
    ui.showToast(
      harvest.status.value.enabled ? 'Memory Harvest enabled' : 'Memory Harvest paused',
      'success',
    );
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function onToggleRecipe(rec: HarvestRecipeRow) {
  const nextEnabled = !(Boolean(rec.enabled) && rec.status === 'active');
  togglingRecipeId.value = rec.recipe_id;
  try {
    await harvest.patchRecipe(rec.recipe_id, { enabled: nextEnabled });
    ui.showToast(
      nextEnabled ? `Enabled ${rec.tool_name}` : `Disabled ${rec.tool_name}`,
      'success',
    );
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    togglingRecipeId.value = null;
  }
}

async function onConfirmRebuild() {
  try {
    const res = await harvest.rebuildHarvest();
    rebuildConfirmOpen.value = false;
    ui.showToast(
      `Rebuilt harvest: purged ${res.purged_entities ?? 0}E / ${res.purged_facts ?? 0}F, saved ${res.entities_saved ?? 0}E / ${res.facts_saved ?? 0}F`,
      'success',
    );
    await refresh();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function onConfirmBulk() {
  if (!bulkConfirmAction.value) return;
  const enabling = bulkConfirmAction.value === 'enable';
  bulkPending.value = true;
  try {
    const res = await harvest.bulkToggleRecipes(enabling);
    ui.showToast(
      enabling
        ? `Enabled ${res.updated} non-fast recipes`
        : `Disabled ${res.updated} recipes`,
      'success',
    );
    bulkConfirmAction.value = null;
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    bulkPending.value = false;
  }
}

async function openRun(runId: string) {
  try {
    await harvest.inspectRun(runId);
    drawerOpen.value = true;
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

function runTone(status: string): 'online' | 'working' | 'offline' | 'neutral' {
  if (status === 'ok' || status === 'no_delta') return 'online';
  if (status === 'running' || status === 'partial') return 'working';
  if (status === 'failed' || status === 'interrupted') return 'offline';
  return 'neutral';
}

onMounted(() => void refresh());
</script>

<template>
  <div class="harvest-tab stack">
    <!-- Top Schedule & Run Toolbar -->
    <BaseCard padding="sm" class="ht-toolbar">
      <div class="ht-toolbar-inner">
        <div class="ht-sched-group">
          <button
            type="button"
            role="switch"
            class="ht-switch"
            :class="{ checked: Boolean(harvest.status.value?.enabled) }"
            :aria-checked="Boolean(harvest.status.value?.enabled)"
            aria-label="Toggle automatic harvest schedule"
            @click="onToggleEnabled"
          >
            <span class="ht-switch-thumb" />
          </button>
          <span class="ht-sched-label">Auto-Schedule</span>
          <BaseBadge :tone="harvest.status.value?.enabled ? 'online' : 'offline'" :dot="true">
            {{ harvest.status.value?.enabled ? 'Enabled' : 'Paused' }}
          </BaseBadge>
          <span v-if="harvest.status.value?.paused_hours" class="ht-meta muted">
            · Quiet {{ harvest.status.value.paused_hours }}
          </span>
          <span v-if="harvest.status.value?.next_due" class="ht-meta muted">
            · Next due <strong class="mono">{{ formatLocalDateTime(harvest.status.value.next_due) }}</strong>
          </span>
        </div>
        <div class="row" style="gap: 8px">
          <BaseButton
            size="sm"
            variant="ghost"
            :loading="harvest.triggeringMode.value === 'rebuild'"
            :disabled="harvest.triggeringMode.value !== null"
            title="Clear non-locked harvested data & delta cache, then re-sweep cleanly"
            @click="rebuildConfirmOpen = true"
          >
            <RotateCcw :size="14" />
            Rebuild
          </BaseButton>
          <BaseButton
            size="sm"
            variant="secondary"
            :loading="harvest.triggeringMode.value === 'dry'"
            :disabled="harvest.triggeringMode.value !== null"
            @click="onTrigger(true)"
          >
            <Sparkles :size="14" />
            Dry Run
          </BaseButton>
          <BaseButton
            size="sm"
            variant="primary"
            :loading="harvest.triggeringMode.value === 'live'"
            :disabled="harvest.triggeringMode.value !== null"
            @click="onTrigger(false)"
          >
            <Play :size="14" />
            Run Now
          </BaseButton>
        </div>
      </div>
    </BaseCard>

    <!-- Live WS Execution Log & Progress Bar -->
    <BaseCard
      v-if="liveProgress || harvest.triggeringMode.value || harvest.status.value?.is_running || hasSyncingRun"
      padding="sm"
      class="ht-live"
    >
      <div class="row" style="justify-content: space-between; align-items: center; gap: 8px">
        <div class="row" style="gap: 8px; align-items: center">
          <BaseBadge
            :tone="
              harvest.triggeringMode.value || harvest.status.value?.is_running || hasSyncingRun
                ? 'working'
                : 'online'
            "
            :dot="true"
          >
            {{
              harvest.triggeringMode.value || harvest.status.value?.is_running
                ? 'Running'
                : hasSyncingRun
                  ? 'Syncing to memory…'
                  : 'Last Stream'
            }}
          </BaseBadge>
          <span v-if="liveProgress" class="mono">{{ liveProgress.run_id }}</span>
          <span>
            Stage: <strong>{{ liveProgress?.stage || 'starting…' }}</strong>
          </span>
          <span v-if="liveProgress" class="mono muted">Step #{{ liveProgress.seq }}</span>
        </div>
        <button
          v-if="liveLogEntries.length"
          type="button"
          class="ht-link"
          @click="showLiveLog = !showLiveLog"
        >
          {{ showLiveLog ? 'Hide log' : `Show log (${liveLogEntries.length})` }}
        </button>
      </div>
      <div class="ht-progress-track">
        <div
          class="ht-progress-fill"
          :class="{
            indeterminate: Boolean(
              harvest.triggeringMode.value || harvest.status.value?.is_running || hasSyncingRun,
            ),
          }"
          :style="{ width: `${Math.max(8, liveProgressPct)}%` }"
        />
      </div>
      <div v-if="showLiveLog && liveLogEntries.length" class="ht-live-log">
        <div v-for="entry in liveLogEntries" :key="entry.seq" class="ht-log-line">
          <span class="mono muted">#{{ entry.seq }}</span>
          <span class="mono muted">{{ formatLocalTime(entry.ts) }}</span>
          <BaseBadge :tone="runTone(entry.status)">{{ entry.stage }}</BaseBadge>
          <span class="mono">{{ entry.label }}</span>
          <span v-if="entry.counts" class="mono muted">{{ formatCounts(entry.counts) }}</span>
        </div>
      </div>
    </BaseCard>

    <div v-if="harvest.status.value" class="stats-grid">
      <BaseCard padding="md">
        <span class="muted">24h Calls / Runs</span>
        <div class="stat-num">
          {{ harvest.status.value.totals_24h.calls }}
          <span class="muted" style="font-size: 12px">
            ({{ harvest.status.value.totals_24h.runs }} runs)
          </span>
        </div>
      </BaseCard>
      <BaseCard padding="md">
        <span class="muted">24h Deltas (+ / ~ / -)</span>
        <div class="stat-num">
          +{{ harvest.status.value.totals_24h.added }} /
          ~{{ harvest.status.value.totals_24h.changed }} /
          -{{ harvest.status.value.totals_24h.removed }}
        </div>
      </BaseCard>
      <BaseCard padding="md">
        <span class="muted">24h Vault Writes</span>
        <div class="stat-num">
          {{ harvest.status.value.totals_24h.entities_saved }}E /
          {{ harvest.status.value.totals_24h.facts_saved }}F
        </div>
      </BaseCard>
      <BaseCard padding="md">
        <span class="muted">Conflicts / Backlog</span>
        <div class="stat-num">
          {{ harvest.status.value.totals_24h.conflicts }} /
          {{ harvest.status.value.backlog_clusters }}
        </div>
      </BaseCard>
      <BaseCard padding="md">
        <span class="muted">Recall Hit-Rate</span>
        <div class="stat-num">
          {{ Math.round(harvest.status.value.recall_kpi.hit_rate * 100) }}%
        </div>
      </BaseCard>
    </div>

    <!-- Runs Table -->
    <BaseCard padding="md">
      <div class="row" style="justify-content: space-between; align-items: center; margin-bottom: 10px; gap: 8px">
        <h2 class="section-title">Harvest Runs</h2>
        <div class="row" style="gap: 6px; align-items: center">
          <select v-model="statusFilter" class="ht-select" @change="refresh">
            <option value="">All statuses</option>
            <option value="ok">ok</option>
            <option value="no_delta">no_delta</option>
            <option value="partial">partial</option>
            <option value="failed">failed</option>
            <option value="interrupted">interrupted</option>
          </select>
          <BaseButton
            size="sm"
            variant="ghost"
            title="Refresh harvest data"
            aria-label="Refresh harvest data"
            :loading="harvest.loading.value"
            @click="refresh"
          >
            <RefreshCw :size="14" />
          </BaseButton>
        </div>
      </div>
      <div v-if="!harvest.runs.value.length" class="muted">
        No harvest runs yet. Click <strong>Dry Run</strong> to preview a sweep.
      </div>
      <table v-else class="ht-table">
        <thead>
          <tr>
            <th>Started</th>
            <th>Trigger</th>
            <th>Status</th>
            <th>Duration</th>
            <th>Calls</th>
            <th>Deltas</th>
            <th>Clusters</th>
            <th>Saved</th>
            <th>Conflicts</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="r in harvest.runs.value"
            :key="r.run_id"
            class="ht-row"
            @click="openRun(r.run_id)"
          >
            <td class="mono">{{ formatLocalDateTime(r.started_at) }}</td>
            <td>{{ r.trigger }}</td>
            <td>
              <BaseBadge :tone="runTone(r.status)" :dot="true">{{ r.status }}</BaseBadge>
              <div v-if="r.error" class="ht-row-err">{{ r.error }}</div>
            </td>
            <td class="mono">{{ r.duration_ms ?? 0 }}ms</td>
            <td class="mono">{{ r.calls }}</td>
            <td class="mono">+{{ r.added }} / ~{{ r.changed }} / -{{ r.removed }}</td>
            <td class="mono">{{ r.clusters }}</td>
            <td class="mono">
              <span>{{ r.entities_saved }}E / {{ r.facts_saved }}F</span>
              <BaseBadge
                v-if="isSyncingMemory(r)"
                tone="working"
                :dot="true"
                style="margin-left: 6px"
              >
                Syncing…
              </BaseBadge>
            </td>
            <td class="mono">{{ r.conflicts }}</td>
            <td style="text-align: right">
              <BaseButton size="sm" variant="ghost" @click.stop="openRun(r.run_id)">
                <Eye :size="14" />
                Inspect
              </BaseButton>
            </td>
          </tr>
        </tbody>
      </table>
    </BaseCard>

    <!-- Integrations Summary -->
    <BaseCard v-if="integrationsSummary.length" padding="md">
      <h2 class="section-title" style="margin-bottom: 8px">Integrations</h2>
      <table class="ht-table">
        <thead>
          <tr>
            <th>Integration Bot</th>
            <th>Recipes</th>
            <th>Active</th>
            <th>Failing</th>
            <th>Last Sweep</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="i in integrationsSummary" :key="i.agent_id">
            <td class="mono">{{ i.agent_id }}</td>
            <td class="mono">{{ i.total }}</td>
            <td class="mono">{{ i.active }}</td>
            <td class="mono">{{ i.failing }}</td>
            <td class="mono">{{ formatLocalDateTime(i.last_run) }}</td>
          </tr>
        </tbody>
      </table>
    </BaseCard>

    <!-- Recipes Table -->
    <BaseCard v-if="harvest.recipes.value.length" padding="md">
      <div class="row" style="justify-content: space-between; align-items: center; margin-bottom: 8px; gap: 8px">
        <h2 class="section-title">Auto-Generated Recipes</h2>
        <div class="row" style="gap: 6px">
          <BaseButton size="sm" variant="ghost" @click="bulkConfirmAction = 'enable'">
            <CheckCircle2 :size="14" />
            Enable All
          </BaseButton>
          <BaseButton size="sm" variant="ghost" @click="bulkConfirmAction = 'disable'">
            <PowerOff :size="14" />
            Disable All
          </BaseButton>
        </div>
      </div>
      <table class="ht-table">
        <thead>
          <tr>
            <th>Integration</th>
            <th>Tool</th>
            <th>Tier</th>
            <th>Interval</th>
            <th>Volatility</th>
            <th>Status</th>
            <th>Fails</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="rec in harvest.recipes.value" :key="rec.recipe_id">
            <td class="mono">{{ rec.agent_id }}</td>
            <td class="mono">{{ rec.tool_name }}</td>
            <td>{{ rec.source }}</td>
            <td class="mono">{{ rec.interval_sec }}s</td>
            <td>{{ rec.volatility }}</td>
            <td>
              <BaseBadge :tone="rec.enabled && rec.status === 'active' ? 'online' : 'offline'" :dot="true">
                {{ rec.enabled && rec.status === 'active' ? 'active' : 'disabled' }}
              </BaseBadge>
            </td>
            <td class="mono">{{ rec.fail_count }}</td>
            <td style="text-align: right">
              <button
                type="button"
                role="switch"
                class="ht-switch"
                :class="{ checked: Boolean(rec.enabled && rec.status === 'active') }"
                :aria-checked="Boolean(rec.enabled && rec.status === 'active')"
                :aria-label="
                  rec.enabled && rec.status === 'active'
                    ? `Disable ${rec.tool_name}`
                    : `Enable ${rec.tool_name}`
                "
                :disabled="togglingRecipeId !== null || bulkPending"
                @click="onToggleRecipe(rec)"
              >
                <span class="ht-switch-thumb" />
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </BaseCard>

    <BaseModal
      :open="rebuildConfirmOpen"
      title="Rebuild Harvested Knowledge"
      destructive
      @close="rebuildConfirmOpen = false"
    >
      <p style="margin: 0; font-size: 13px">
        Clear all non-locked harvested facts, harvest-only entities, and delta cache, then
        immediately run a fresh deterministic sweep? Manual/chat memories, Markdown notes,
        and user-locked overrides are preserved.
      </p>
      <template #footer>
        <BaseButton
          size="sm"
          variant="ghost"
          :disabled="harvest.triggeringMode.value === 'rebuild'"
          @click="rebuildConfirmOpen = false"
        >
          Cancel
        </BaseButton>
        <BaseButton
          size="sm"
          variant="danger"
          :loading="harvest.triggeringMode.value === 'rebuild'"
          @click="onConfirmRebuild"
        >
          Rebuild Now
        </BaseButton>
      </template>
    </BaseModal>

    <BaseModal
      :open="bulkConfirmAction !== null"
      :title="bulkConfirmAction === 'enable' ? 'Enable All Harvest Recipes' : 'Disable All Harvest Recipes'"
      :destructive="bulkConfirmAction === 'disable'"
      @close="bulkConfirmAction = null"
    >
      <p v-if="bulkConfirmAction === 'enable'" style="margin: 0; font-size: 13px">
        Enable all non-fast harvest recipes and reset failure counters? Fast-changing recipes
        (such as weather) stay skipped.
      </p>
      <p v-else style="margin: 0; font-size: 13px">
        Disable all harvest recipes? Scheduled and manual runs will skip every tool until
        re-enabled.
      </p>
      <template #footer>
        <BaseButton size="sm" variant="ghost" :disabled="bulkPending" @click="bulkConfirmAction = null">
          Cancel
        </BaseButton>
        <BaseButton
          size="sm"
          :variant="bulkConfirmAction === 'disable' ? 'danger' : 'primary'"
          :loading="bulkPending"
          @click="onConfirmBulk"
        >
          {{ bulkConfirmAction === 'enable' ? 'Enable All' : 'Disable All' }}
        </BaseButton>
      </template>
    </BaseModal>

    <HarvestRunDrawer
      :open="drawerOpen"
      :run="harvest.selectedRun.value"
      :steps="harvest.selectedSteps.value"
      :bundle="harvest.selectedBundle.value"
      @close="drawerOpen = false"
    />
  </div>
</template>

<style scoped>
.ht-toolbar-inner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
}
.ht-sched-group {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.ht-sched-label {
  font-size: 13px;
  font-weight: 600;
}
.ht-meta {
  font-size: 12px;
}
.stats-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 10px;
}
.stat-num {
  font-size: 18px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  margin-top: 4px;
}
.section-title {
  font-size: 14px;
  font-weight: 600;
  margin: 0;
}
.ht-select {
  background: var(--bg-surface);
  color: var(--text-primary);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  padding: 4px 8px;
  font-size: 12px;
}
.ht-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
.ht-table th,
.ht-table td {
  text-align: left;
  padding: 6px 8px;
  border-bottom: 1px solid var(--border-subtle);
}
.ht-row {
  cursor: pointer;
}
.ht-row:hover {
  background: var(--bg-subtle);
}
.mono {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
}
.ht-link {
  background: none;
  border: none;
  color: var(--accent);
  cursor: pointer;
  font-size: 12px;
  padding: 0;
}
.ht-live-log {
  margin-top: 8px;
  max-height: 180px;
  overflow-y: auto;
  border-top: 1px solid var(--border-subtle);
  padding-top: 6px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.ht-log-line {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 11px;
  flex-wrap: wrap;
}
.ht-progress-track {
  margin-top: 8px;
  height: 6px;
  width: 100%;
  background: var(--border-subtle);
  border-radius: 3px;
  overflow: hidden;
}
.ht-progress-fill {
  height: 100%;
  background: var(--accent);
  transition: width 220ms ease;
}
.ht-progress-fill.indeterminate {
  animation: ht-pulse 1.4s ease-in-out infinite;
}
@keyframes ht-pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.45; }
}
.ht-row-err {
  margin-top: 3px;
  color: var(--danger);
  font-size: 11px;
  font-family: var(--font-mono);
  max-width: 240px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ht-switch {
  position: relative;
  display: inline-flex;
  align-items: center;
  width: 32px;
  height: 18px;
  padding: 2px;
  border-radius: 999px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  cursor: pointer;
  transition: background 150ms ease, border-color 150ms ease;
}
.ht-switch.checked {
  background: var(--accent);
  border-color: var(--accent);
}
.ht-switch:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.ht-switch-thumb {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: var(--text-secondary);
  transition: transform 150ms ease, background 150ms ease;
}
.ht-switch.checked .ht-switch-thumb {
  transform: translateX(14px);
  background: #ffffff;
}
</style>
