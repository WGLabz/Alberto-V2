<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { Activity, RefreshCw, Search } from 'lucide-vue-next';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import BaseCard from '@/components/base/BaseCard.vue';
import BaseDrawer from '@/components/base/BaseDrawer.vue';
import BaseInput from '@/components/base/BaseInput.vue';
import HarvestTab from '@/components/observability/harvest/HarvestTab.vue';
import { useApi } from '@/composables/useApi';
import { useVillageWs } from '@/composables/useVillageWs';
import { useUiStore } from '@/stores/ui';

interface UnifiedEvent {
  id: string;
  type: string;
  summary: string;
  ts: string;
  source: 'live' | 'audit';
  raw: Record<string, unknown>;
}

const { request } = useApi();
const ws = useVillageWs();
const ui = useUiStore();

const auditRows = ref<UnifiedEvent[]>([]);
const loading = ref(true);
const search = ref('');
const activeTab = ref<'events' | 'harvest'>('events');
const category = ref<'all' | 'mesh' | 'scout' | 'memory' | 'approval' | 'maintenance' | 'error'>('all');
const selectedEvent = ref<UnifiedEvent | null>(null);

interface MaintenanceDrift {
  interval_sec: number;
  last_run_at: string | null;
  last_duration_ms?: number;
  last_checked?: number;
  last_drifted?: number;
  last_errors?: Array<{ integration_id: string; display_label: string; error: string; consecutive_failures: number }>;
}

const maintenanceDrift = ref<MaintenanceDrift | null>(null);

const onlineAgents = computed(
  () => ws.agents.value.filter((a) => a.status === 'online' || a.status === 'working').length,
);
const sleepingAgents = computed(
  () => ws.agents.value.filter((a) => a.status === 'sleeping' || a.status === 'offline').length,
);

const allEvents = computed<UnifiedEvent[]>(() => {
  const live: UnifiedEvent[] = ws.events.value.map((ev) => ({
    id: `ws-${ev.event_id}`,
    type: ev.type,
    summary: String(ev.data.summary ?? ev.data.agent_id ?? ev.data.tool_name ?? ev.type),
    ts: ev.ts,
    source: 'live',
    raw: ev as unknown as Record<string, unknown>,
  }));
  const seen = new Set(live.map((e) => e.id));
  return [...live, ...auditRows.value.filter((a) => !seen.has(a.id))];
});

const filteredEvents = computed(() => {
  const q = search.value.trim().toLowerCase();
  return allEvents.value.filter((ev) => {
    if (category.value === 'mesh' && !ev.type.includes('mesh') && !ev.type.includes('agent')) return false;
    if (category.value === 'scout' && !ev.type.startsWith('scout.')) return false;
    if (category.value === 'memory' && !ev.type.includes('memory')) return false;
    if (category.value === 'approval' && !ev.type.includes('approval')) return false;
    if (category.value === 'maintenance' && !ev.type.startsWith('mcp.')) return false;
    if (category.value === 'error' && !ev.type.includes('fail') && !ev.type.includes('error') && !ev.type.includes('alert') && !ev.type.includes('unreachable')) {
      return false;
    }
    if (!q) return true;
    return ev.type.toLowerCase().includes(q) || ev.summary.toLowerCase().includes(q);
  });
});

function badgeTone(type: string): 'online' | 'working' | 'approval' | 'danger' | 'neutral' {
  if (type.includes('fail') || type.includes('error') || type.includes('alert') || type.includes('unreachable')) return 'danger';
  if (type.includes('approval') || type.includes('drift_detected')) return 'approval';
  if (type.includes('mesh') || type.includes('working')) return 'working';
  if (type.includes('online') || type.includes('completed')) return 'online';
  return 'neutral';
}

function telemetryChip(ev: UnifiedEvent): string {
  const rawMeta = ev.raw.metadata_json;
  let meta: Record<string, unknown> | null = null;
  if (typeof rawMeta === 'string' && rawMeta.trim()) {
    try {
      meta = JSON.parse(rawMeta) as Record<string, unknown>;
    } catch {
      meta = null;
    }
  } else if (ev.raw.metadata && typeof ev.raw.metadata === 'object') {
    meta = ev.raw.metadata as Record<string, unknown>;
  }
  const tel = (meta?.telemetry ?? null) as Record<string, unknown> | null;
  const parts: string[] = [];
  if (tel) {
    const tok = Number(tel.total_tokens || 0);
    const tps = Number(tel.tokens_per_sec || 0);
    if (tok > 0) parts.push(`${tok} tok`);
    if (tps > 0) parts.push(`${tps} tok/s`);
  }
  const durMs = Number(ev.raw.duration_ms || 0);
  if (durMs > 0 && (tel || ev.type.startsWith('scout.'))) {
    parts.push(durMs >= 1000 ? `${(durMs / 1000).toFixed(1)}s` : `${durMs}ms`);
  }
  return parts.join(' · ');
}

interface ExecStep {
  name: string;
  status: string;
  duration_ms?: number;
  detail?: string;
}

function selectedSteps(ev: UnifiedEvent): ExecStep[] {
  const rawMeta = ev.raw.metadata_json;
  let meta: Record<string, unknown> | null = null;
  if (typeof rawMeta === 'string' && rawMeta.trim()) {
    try {
      meta = JSON.parse(rawMeta) as Record<string, unknown>;
    } catch {
      return [];
    }
  } else if (ev.raw.metadata && typeof ev.raw.metadata === 'object') {
    meta = ev.raw.metadata as Record<string, unknown>;
  }
  const arr = meta?.steps;
  return Array.isArray(arr) ? (arr as ExecStep[]) : [];
}

async function loadAudit() {
  loading.value = true;
  try {
    const boot = await request<{
      delta_events: Array<{ id: number; event_type?: string; summary?: string; created_at?: string } & Record<string, unknown>>;
      maintenance?: { mcp_drift?: MaintenanceDrift };
    }>('/api/v1/bootstrap');
    maintenanceDrift.value = boot.maintenance?.mcp_drift ?? null;
    auditRows.value = (boot.delta_events ?? [])
      .slice(-60)
      .reverse()
      .map((row) => ({
        id: `audit-${row.id}`,
        type: row.event_type || 'event',
        summary: row.summary || row.event_type || 'Activity recorded',
        ts: row.created_at || '',
        source: 'audit',
        raw: row,
      }));
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    loading.value = false;
  }
}

onMounted(() => void loadAudit());
</script>

<template>
  <div class="obs-page stack">
    <div class="page-header">
      <div>
        <h1 class="page-header-title">Observability</h1>
        <p class="page-header-sub">
          Live mesh telemetry, agent health, and audit log inspector.
        </p>
      </div>
      <div class="row" style="gap: 8px">
        <div class="obs-tabs" role="tablist">
          <button
            type="button"
            role="tab"
            :aria-selected="activeTab === 'events'"
            class="obs-tab-btn"
            :class="{ active: activeTab === 'events' }"
            @click="activeTab = 'events'"
          >
            Events
          </button>
          <button
            type="button"
            role="tab"
            :aria-selected="activeTab === 'harvest'"
            class="obs-tab-btn"
            :class="{ active: activeTab === 'harvest' }"
            @click="activeTab = 'harvest'"
          >
            Harvest
          </button>
        </div>
        <BaseButton v-if="activeTab === 'events'" size="sm" :loading="loading" @click="loadAudit">
          <RefreshCw :size="14" />
          Refresh
        </BaseButton>
      </div>
    </div>

    <HarvestTab v-if="activeTab === 'harvest'" />

    <template v-else>
    <!-- Health Summary Strip -->
    <div class="stats-grid">
      <BaseCard padding="md">
        <span class="muted">Mesh Hub</span>
        <div class="stat-val row" style="margin-top: 4px">
          <BaseBadge :tone="ws.connected.value ? 'online' : 'offline'">
            {{ ws.connected.value ? 'Connected' : 'Reconnecting' }}
          </BaseBadge>
        </div>
      </BaseCard>
      <BaseCard padding="md">
        <span class="muted">Awake Agents</span>
        <div class="stat-num">{{ onlineAgents }}</div>
      </BaseCard>
      <BaseCard padding="md">
        <span class="muted">Sleeping Agents</span>
        <div class="stat-num">{{ sleepingAgents }}</div>
      </BaseCard>
      <BaseCard padding="md">
        <span class="muted">Captured Events</span>
        <div class="stat-num">{{ allEvents.length }}</div>
      </BaseCard>
      <BaseCard padding="md">
        <span class="muted">MCP Drift Watch</span>
        <div class="row" style="margin-top: 6px; gap: 6px; flex-wrap: wrap">
          <BaseBadge
            :tone="
              !maintenanceDrift || maintenanceDrift.interval_sec <= 0
                ? 'neutral'
                : (maintenanceDrift.last_errors?.length ?? 0) > 0
                  ? 'danger'
                  : (maintenanceDrift.last_drifted ?? 0) > 0
                    ? 'approval'
                    : maintenanceDrift.last_run_at
                      ? 'online'
                      : 'neutral'
            "
          >
            {{
              !maintenanceDrift || maintenanceDrift.interval_sec <= 0
                ? 'Off'
                : !maintenanceDrift.last_run_at
                  ? 'Pending'
                  : (maintenanceDrift.last_errors?.length ?? 0) > 0
                    ? `${maintenanceDrift.last_errors!.length} error(s)`
                    : (maintenanceDrift.last_drifted ?? 0) > 0
                      ? `${maintenanceDrift.last_drifted} drifted`
                      : 'Clean'
            }}
          </BaseBadge>
          <span v-if="maintenanceDrift?.last_run_at" class="muted mono" style="font-size: 11px">
            {{ maintenanceDrift.last_checked ?? 0 }} checked
          </span>
        </div>
      </BaseCard>
    </div>

    <!-- Filter Toolbar -->
    <div class="row-between toolbar">
      <div class="chip-row">
        <button
          v-for="cat in [
            { id: 'all', label: 'All Events' },
            { id: 'mesh', label: 'Mesh & Agents' },
            { id: 'scout', label: 'Scouts' },
            { id: 'memory', label: 'Memory' },
            { id: 'approval', label: 'Approvals' },
            { id: 'maintenance', label: 'Maintenance' },
            { id: 'error', label: 'Alerts & Errors' },
          ]"
          :key="cat.id"
          type="button"
          class="filter-chip"
          :class="{ active: category === cat.id }"
          @click="category = cat.id as typeof category"
        >
          {{ cat.label }}
        </button>
      </div>
      <div class="search-box">
        <Search :size="14" class="search-ic" />
        <BaseInput v-model="search" placeholder="Filter events..." />
      </div>
    </div>

    <!-- Event Stream Table -->
    <BaseCard padding="sm" class="log-card">
      <div v-if="filteredEvents.length === 0" class="empty-state">
        <Activity :size="24" />
        <p class="empty-state-title">No matching events</p>
        <p class="muted">Adjust your filters or wait for live activity from the Mesh Hub.</p>
      </div>
      <div v-else class="log-list">
        <button
          v-for="ev in filteredEvents"
          :key="ev.id"
          type="button"
          class="log-row"
          @click="selectedEvent = ev"
        >
          <BaseBadge :tone="badgeTone(ev.type)">{{ ev.type }}</BaseBadge>
          <span class="log-summary">{{ ev.summary }}</span>
          <span class="row log-right">
            <span v-if="telemetryChip(ev)" class="tel-chip mono">{{ telemetryChip(ev) }}</span>
            <span class="mono muted log-ts">{{ ev.ts ? new Date(ev.ts).toLocaleTimeString() : '—' }}</span>
          </span>
        </button>
      </div>
    </BaseCard>

    <BaseDrawer
      :open="Boolean(selectedEvent)"
      :title="selectedEvent?.type || 'Event Details'"
      @close="selectedEvent = null"
    >
      <div v-if="selectedEvent" class="stack">
        <div class="row-between">
          <BaseBadge :tone="badgeTone(selectedEvent.type)">{{ selectedEvent.source }}</BaseBadge>
          <span class="mono muted">{{ selectedEvent.ts }}</span>
        </div>
        <p>{{ selectedEvent.summary }}</p>
        <div v-if="selectedSteps(selectedEvent).length > 0" class="step-trace">
          <div class="muted" style="font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em">
            Execution Steps
          </div>
          <div v-for="(st, i) in selectedSteps(selectedEvent)" :key="i" class="step-row">
            <div class="row-between">
              <div class="row" style="gap: 6px">
                <BaseBadge :tone="st.status === 'error' ? 'danger' : st.status === 'ok' ? 'online' : 'neutral'">
                  {{ st.status }}
                </BaseBadge>
                <span class="mono" style="font-size: 12px; font-weight: 600">{{ st.name }}</span>
              </div>
              <span class="mono muted" style="font-size: 11px">{{ st.duration_ms ?? 0 }}ms</span>
            </div>
            <div v-if="st.detail" class="muted" style="font-size: 12px; margin-top: 2px">{{ st.detail }}</div>
          </div>
        </div>
        <pre class="json-block mono">{{ JSON.stringify(selectedEvent.raw, null, 2) }}</pre>
      </div>
    </BaseDrawer>
    </template>
  </div>
</template>

<style scoped>
.obs-tabs {
  display: inline-flex;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  overflow: hidden;
}
.obs-tab-btn {
  background: transparent;
  color: var(--text-muted);
  border: none;
  padding: 5px 12px;
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
}
.obs-tab-btn.active {
  background: var(--bg-subtle);
  color: var(--text-primary);
}
.obs-page {
  width: 100%;
  max-width: var(--page-max-width);
  margin: 0 auto;
}
.stats-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(168px, 1fr));
  gap: var(--space-3);
}
.stat-num {
  font-family: var(--font-sans);
  font-variant-numeric: tabular-nums;
  font-size: var(--text-lg);
  font-weight: 600;
  margin-top: 2px;
}
.toolbar {
  flex-wrap: wrap;
}
.search-box {
  position: relative;
  min-width: 220px;
}
.search-box :deep(.field-input) {
  padding-right: 30px;
}
.search-ic {
  position: absolute;
  right: 10px;
  top: 50%;
  transform: translateY(-50%);
  color: var(--text-secondary);
  pointer-events: none;
}
.log-list {
  display: flex;
  flex-direction: column;
}
.log-row {
  width: 100%;
  text-align: left;
  display: grid;
  grid-template-columns: minmax(156px, 184px) minmax(0, 1fr) auto;
  align-items: center;
  justify-items: start;
  gap: var(--space-3);
  padding: 7px var(--space-3);
  border: none;
  border-bottom: 1px solid var(--border-subtle);
  background: transparent;
  cursor: pointer;
  transition: background var(--transition-fast);
}
.log-row:last-child {
  border-bottom: none;
}
.log-row:hover {
  background: var(--bg-hover);
}
.log-summary {
  font-size: var(--text-sm);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.log-ts {
  font-size: var(--text-xs);
}
.log-right {
  gap: 8px;
  white-space: nowrap;
}
.tel-chip {
  font-size: 11px;
  padding: 1px 6px;
  border-radius: 999px;
  color: var(--text-secondary);
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  font-variant-numeric: tabular-nums;
}
.json-block {
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: var(--space-3);
  font-size: var(--text-xs);
  overflow-x: auto;
  margin: 0;
}
.step-trace {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.step-row {
  padding: 8px 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
}
@media (max-width: 800px) {
  .stats-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .log-row {
    grid-template-columns: 1fr auto;
  }
}
</style>
