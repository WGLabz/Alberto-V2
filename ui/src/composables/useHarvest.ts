import { ref } from 'vue';
import { useApi } from './useApi';

export interface HarvestRunSummary {
  run_id: string;
  trigger: string;
  started_at: string;
  finished_at?: string | null;
  duration_ms?: number | null;
  status: string;
  recipes: number;
  calls: number;
  workers_woken: number;
  items_seen: number;
  added: number;
  changed: number;
  removed: number;
  skipped_fast: number;
  clusters: number;
  minion_calls: number;
  entities_saved: number;
  facts_saved: number;
  conflicts: number;
  backlog_clusters: number;
  memory_decision?: string | null;
  error?: string | null;
}

export interface HarvestRunStep {
  run_id: string;
  seq: number;
  parent_seq?: number | null;
  stage: string;
  recipe_id?: string | null;
  agent_id?: string | null;
  tool_name?: string | null;
  args_json?: string | null;
  status: string;
  started_at: string;
  duration_ms?: number | null;
  counts_json?: string | null;
  sample_json?: string | null;
  error?: string | null;
}

export interface HarvestRecipeRow {
  recipe_id: string;
  agent_id: string;
  tool_name: string;
  source: string;
  interval_sec: number;
  volatility: string;
  wake_policy: string;
  scope: string;
  enabled: number;
  status: string;
  fail_count: number;
  last_error?: string | null;
  last_run_at?: string | null;
  next_run_at?: string | null;
}

export interface HarvestStatusPayload {
  enabled: boolean;
  is_running: boolean;
  paused_hours: string;
  last_run: HarvestRunSummary | null;
  next_due: string | null;
  backlog_clusters: number;
  recipes_summary: {
    total: number;
    active: number;
    disabled: number;
    auth_required: number;
    unsweepable: number;
  };
  failing_recipes: Array<{
    recipe_id: string;
    agent_id: string;
    tool_name: string;
    status: string;
    fail_count: number;
    last_error?: string | null;
  }>;
  totals_24h: {
    runs: number;
    calls: number;
    added: number;
    changed: number;
    removed: number;
    entities_saved: number;
    facts_saved: number;
    conflicts: number;
  };
  recall_kpi: {
    total_turns: number;
    harvest_turns: number;
    hit_rate: number;
  };
}

export function useHarvest() {
  const api = useApi();
  const loading = ref(false);
  const triggeringMode = ref<'dry' | 'live' | 'rebuild' | null>(null);
  const status = ref<HarvestStatusPayload | null>(null);
  const runs = ref<HarvestRunSummary[]>([]);
  const recipes = ref<HarvestRecipeRow[]>([]);
  const selectedRun = ref<HarvestRunSummary | null>(null);
  const selectedSteps = ref<HarvestRunStep[]>([]);
  const selectedBundle = ref<Record<string, unknown> | null>(null);

  async function refreshAll(statusFilter = '') {
    loading.value = true;
    try {
      const qs = statusFilter ? `?limit=50&status=${encodeURIComponent(statusFilter)}` : '?limit=50';
      const [st, rns, rcs] = await Promise.all([
        api.request<HarvestStatusPayload>('/api/v1/harvest/status'),
        api.request<{ items: HarvestRunSummary[] }>(`/api/v1/harvest/runs${qs}`),
        api.request<{ items: HarvestRecipeRow[] }>('/api/v1/harvest/recipes'),
      ]);
      status.value = st;
      runs.value = rns.items ?? [];
      recipes.value = rcs.items ?? [];
    } finally {
      loading.value = false;
    }
  }

  async function inspectRun(runId: string) {
    const det = await api.request<{ run: HarvestRunSummary; steps: HarvestRunStep[] }>(
      `/api/v1/harvest/runs/${encodeURIComponent(runId)}`,
    );
    selectedRun.value = det.run;
    selectedSteps.value = det.steps ?? [];
    selectedBundle.value = null;
    try {
      const bun = await api.request<{ bundle: Record<string, unknown> }>(
        `/api/v1/harvest/runs/${encodeURIComponent(runId)}/bundle`,
      );
      selectedBundle.value = bun.bundle ?? null;
    } catch {
      selectedBundle.value = null;
    }
  }

  async function triggerRun(dryRun: boolean, agentId?: string) {
    triggeringMode.value = dryRun ? 'dry' : 'live';
    try {
      return await api.request<Record<string, unknown>>('/api/v1/harvest/run', {
        method: 'POST',
        body: JSON.stringify({
          dry_run: dryRun,
          ...(agentId ? { agent_id: agentId } : {}),
        }),
      });
    } finally {
      triggeringMode.value = null;
    }
  }

  async function rebuildHarvest(agentId?: string) {
    triggeringMode.value = 'rebuild';
    try {
      return await api.request<Record<string, unknown>>('/api/v1/harvest/rebuild', {
        method: 'POST',
        body: JSON.stringify(agentId ? { agent_id: agentId } : {}),
      });
    } finally {
      triggeringMode.value = null;
    }
  }

  async function setEnabled(enabled: boolean) {
    await api.request('/api/v1/harvest/settings', {
      method: 'PATCH',
      body: JSON.stringify({ enabled }),
    });
    await refreshAll();
  }

  async function patchRecipe(
    recipeId: string,
    patch: Partial<Pick<HarvestRecipeRow, 'interval_sec' | 'volatility' | 'wake_policy'>> & {
      enabled?: boolean;
    },
  ) {
    await api.request(`/api/v1/harvest/recipes/${encodeURIComponent(recipeId)}`, {
      method: 'PATCH',
      body: JSON.stringify(patch),
    });
    await refreshAll();
  }

  async function bulkToggleRecipes(enabled: boolean, includeFast = false) {
    const res = await api.request<{ ok: boolean; enabled: boolean; updated: number }>(
      '/api/v1/harvest/recipes/bulk',
      {
        method: 'POST',
        body: JSON.stringify({ enabled, include_fast: includeFast }),
      },
    );
    await refreshAll();
    return res;
  }

  return {
    loading,
    triggeringMode,
    status,
    runs,
    recipes,
    selectedRun,
    selectedSteps,
    selectedBundle,
    refreshAll,
    inspectRun,
    triggerRun,
    rebuildHarvest,
    setEnabled,
    patchRecipe,
    bulkToggleRecipes,
  };
}
