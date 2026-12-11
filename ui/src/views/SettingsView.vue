<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import BaseCard from '@/components/base/BaseCard.vue';
import BaseInput from '@/components/base/BaseInput.vue';
import { useApi } from '@/composables/useApi';
import { useAuthStore, type UserInfo } from '@/stores/auth';
import { useUiStore } from '@/stores/ui';

interface EndpointRow {
  id: string;
  display_name: string;
  provider_type: string;
  base_url: string;
  default_model: string;
  is_default_master?: number | boolean;
  is_default_specialist?: number | boolean;
}

interface EndpointDraft {
  id: string;
  display_name: string;
  base_url: string;
  default_model: string;
  api_key: string;
  is_default_master: boolean;
  is_default_specialist: boolean;
  isNew: boolean;
}

interface VectorConfigState {
  active_collection: string;
  model_name: string;
  dimensions: number;
  provider: string;
  total_vectors: number;
}

interface RerankerConfigState {
  enabled: boolean;
  base_url: string;
  model_name: string;
  top_k: number;
}

const { request } = useApi();
const auth = useAuthStore();
const ui = useUiStore();

type TabId = 'models' | 'people';
const tabs = computed<{ id: TabId; label: string }[]>(() =>
  auth.isOwner
    ? [
        { id: 'models', label: 'Models' },
        { id: 'people', label: 'People' },
      ]
    : [{ id: 'models', label: 'Models' }],
);
const activeTab = ref<TabId>('models');

// ---- Models tab -------------------------------------------------------
const endpoints = ref<EndpointRow[]>([]);
const discoveredModels = ref<Record<string, string[]>>({});
const testing = ref<Record<string, boolean>>({});
const saving = ref(false);
const draft = ref<EndpointDraft | null>(null);
const draftErrors = reactive<{ id?: string; base_url?: string; default_model?: string }>({});

const isMaster = (ep: EndpointRow) => Boolean(ep.is_default_master);
const isSpecialist = (ep: EndpointRow) => Boolean(ep.is_default_specialist);
const modelOptions = computed(() => {
  const d = draft.value;
  if (!d) return [];
  const found = discoveredModels.value[d.id] ?? [];
  return d.default_model && !found.includes(d.default_model) ? [d.default_model, ...found] : found;
});

function startAdd() {
  clearErrors();
  draft.value = {
    id: '',
    display_name: '',
    base_url: '',
    default_model: '',
    api_key: '',
    is_default_master: false,
    is_default_specialist: false,
    isNew: true,
  };
}

function startEdit(ep: EndpointRow) {
  clearErrors();
  draft.value = {
    id: ep.id,
    display_name: ep.display_name,
    base_url: ep.base_url,
    default_model: ep.default_model,
    api_key: '',
    is_default_master: isMaster(ep),
    is_default_specialist: isSpecialist(ep),
    isNew: false,
  };
}

function cancelEdit() {
  draft.value = null;
  clearErrors();
}

function clearErrors() {
  draftErrors.id = undefined;
  draftErrors.base_url = undefined;
  draftErrors.default_model = undefined;
}

function validate(d: EndpointDraft): boolean {
  clearErrors();
  if (!d.id.trim()) draftErrors.id = 'Endpoint ID is required';
  if (!/^https?:\/\/.+/i.test(d.base_url.trim())) {
    draftErrors.base_url = 'Enter a full URL, e.g. http://192.168.0.8:8000/v1';
  }
  if (!d.default_model.trim()) draftErrors.default_model = 'Default model is required';
  return !draftErrors.id && !draftErrors.base_url && !draftErrors.default_model;
}

async function postEndpoint(row: {
  id: string;
  display_name: string;
  base_url: string;
  default_model: string;
  api_key?: string;
  is_default_master: boolean;
  is_default_specialist: boolean;
}) {
  await request('/api/v1/llm-endpoints', {
    method: 'POST',
    body: JSON.stringify({
      id: row.id.trim(),
      display_name: row.display_name.trim() || row.id.trim(),
      provider_type: 'openai_compatible',
      base_url: row.base_url.trim(),
      default_model: row.default_model.trim(),
      api_key: row.api_key?.trim() || undefined,
      is_default_master: row.is_default_master,
      is_default_specialist: row.is_default_specialist,
    }),
  });
}

async function saveDraft() {
  const d = draft.value;
  if (!d || !validate(d)) return;
  saving.value = true;
  try {
    await postEndpoint(d);
    ui.showToast(`Saved endpoint ${d.id}`, 'success');
    draft.value = null;
    await loadAll();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    saving.value = false;
  }
}

async function setDefault(ep: EndpointRow, role: 'master' | 'specialist') {
  try {
    await postEndpoint({
      id: ep.id,
      display_name: ep.display_name,
      base_url: ep.base_url,
      default_model: ep.default_model,
      is_default_master: role === 'master' ? true : isMaster(ep),
      is_default_specialist: role === 'specialist' ? true : isSpecialist(ep),
    });
    ui.showToast(`${ep.display_name} is now the default for ${role}`, 'success');
    await loadAll();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function testConnection(id: string) {
  if (!id) return;
  testing.value[id] = true;
  try {
    const res = await request<{ models: string[] }>(
      `/api/v1/llm-endpoints/${encodeURIComponent(id)}/models`,
    );
    discoveredModels.value[id] = res.models;
    ui.showToast(`Connected to ${id}: ${res.models.length} model(s) found`, 'success');
  } catch (err) {
    discoveredModels.value[id] = [];
    ui.showToast(`Cannot reach ${id}: ${(err as Error).message}`, 'danger');
  } finally {
    testing.value[id] = false;
  }
}

const applying = ref<Record<string, boolean>>({});

interface AgentRow {
  id: string;
  category?: string;
  status?: string;
  llm_endpoint_id?: string | null;
}

/** Point every LLM-backed agent at this endpoint + its default model. */
async function applyToAll(ep: EndpointRow) {
  const ok = window.confirm(
    `Set ${ep.display_name} / ${ep.default_model} as the model for ALL agents (Butler, bots, minions)?\nOnline bots will be restarted.`,
  );
  if (!ok) return;
  applying.value[ep.id] = true;
  try {
    const { items } = await request<{ items: AgentRow[] }>('/api/v1/agents');
    const llmAgents = items.filter((a) => a.llm_endpoint_id);
    let updated = 0;
    let restartFailed = 0;
    for (const a of llmAgents) {
      await request(`/api/v1/agents/${encodeURIComponent(a.id)}/runtime`, {
        method: 'PATCH',
        body: JSON.stringify({ llm_endpoint_id: ep.id, model_name: ep.default_model }),
      });
      updated += 1;
      if (a.status === 'online' && a.category !== 'minion') {
        try {
          await request(`/api/v1/agents/${encodeURIComponent(a.id)}/restart`, { method: 'POST' });
        } catch {
          restartFailed += 1;
        }
      }
    }
    ui.showToast(
      restartFailed
        ? `Updated ${updated} agents; ${restartFailed} need a manual restart`
        : `Applied ${ep.default_model} to ${updated} agents`,
      restartFailed ? 'info' : 'success',
    );
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    applying.value[ep.id] = false;
  }
}

function pickModel(ep: EndpointRow, model: string) {
  void postEndpoint({
    id: ep.id,
    display_name: ep.display_name,
    base_url: ep.base_url,
    default_model: model,
    is_default_master: isMaster(ep),
    is_default_specialist: isSpecialist(ep),
  })
    .then(() => {
      ui.showToast(`${ep.display_name} now uses ${model}`, 'success');
      return loadAll();
    })
    .catch((err: Error) => ui.showToast(err.message, 'danger'));
}

// ---- Memory tab -------------------------------------------------------
const vectorState = ref<VectorConfigState | null>(null);
const embBaseUrl = ref('');
const embModel = ref('BAAI/bge-m3');
const embDims = ref('1024');
const savingEmb = ref(false);

const rerankState = ref<RerankerConfigState | null>(null);
const rerankEnabled = ref(false);
const rerankBaseUrl = ref('');
const rerankModel = ref('BAAI/bge-reranker-v2-m3');
const rerankTopK = ref('20');
const savingRerank = ref(false);

// ---- People tab (Owner-only) ------------------------------------------
const users = ref<UserInfo[]>([]);
const newUser = reactive({
  display_name: '',
  username: '',
  password: '',
  role: 'adult' as 'adult' | 'child',
});
const creatingUser = ref(false);
const pairPreview = ref<{ display_name: string; pair_code: string; base_url: string } | null>(null);

async function loadUsers() {
  if (!auth.isOwner) return;
  try {
    const res = await request<{ items: UserInfo[] }>('/api/v1/users');
    users.value = res.items;
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function createUser() {
  if (!newUser.username.trim() || !newUser.display_name.trim() || !newUser.password) return;
  creatingUser.value = true;
  try {
    await request<UserInfo>('/api/v1/users', {
      method: 'POST',
      body: JSON.stringify({
        username: newUser.username.trim(),
        display_name: newUser.display_name.trim(),
        password: newUser.password,
        role: newUser.role,
      }),
    });
    ui.showToast(`Added ${newUser.display_name} (${newUser.role})`, 'success');
    newUser.display_name = '';
    newUser.username = '';
    newUser.password = '';
    await loadUsers();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    creatingUser.value = false;
  }
}

async function toggleUserActive(u: UserInfo) {
  try {
    await request<UserInfo>(`/api/v1/users/${encodeURIComponent(u.id)}`, {
      method: 'PATCH',
      body: JSON.stringify({ is_active: !u.is_active }),
    });
    ui.showToast(`${u.display_name} ${u.is_active ? 'deactivated' : 'reactivated'}`, 'info');
    await loadUsers();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function generateUserQr(u: UserInfo) {
  try {
    const res = await request<{ pair_code: string; base_url: string }>('/api/v1/auth/pair/qr', {
      method: 'POST',
      body: JSON.stringify({ target_user_id: u.id }),
    });
    pairPreview.value = {
      display_name: u.display_name,
      pair_code: res.pair_code,
      base_url: res.base_url,
    };
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function loadAll() {
  try {
    const epRes = await request<{ items: EndpointRow[] }>('/api/v1/llm-endpoints');
    endpoints.value = epRes.items;
    if (auth.isOwner) {
      const [vec, rrk] = await Promise.all([
        request<VectorConfigState>('/api/v1/memory/vectors?limit=1'),
        request<RerankerConfigState>('/api/v1/memory/reranker/config'),
      ]);
      vectorState.value = vec;
      embModel.value = vec.model_name;
      embDims.value = String(vec.dimensions);
      if (!embBaseUrl.value && epRes.items.length > 0) {
        embBaseUrl.value = epRes.items[0].base_url;
      }
      rerankState.value = rrk;
      rerankEnabled.value = rrk.enabled;
      rerankBaseUrl.value = rrk.base_url || embBaseUrl.value;
      rerankModel.value = rrk.model_name || 'BAAI/bge-reranker-v2-m3';
      rerankTopK.value = String(rrk.top_k || 20);
      await loadUsers();
    }
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function saveRerankerConfig() {
  savingRerank.value = true;
  try {
    const updated = await request<RerankerConfigState>('/api/v1/memory/reranker/config', {
      method: 'PUT',
      body: JSON.stringify({
        enabled: rerankEnabled.value,
        base_url: rerankBaseUrl.value.trim() || undefined,
        model_name: rerankModel.value.trim() || undefined,
        top_k: Number(rerankTopK.value) || 20,
      }),
    });
    rerankState.value = updated;
    rerankEnabled.value = updated.enabled;
    rerankBaseUrl.value = updated.base_url;
    rerankModel.value = updated.model_name;
    rerankTopK.value = String(updated.top_k);
    ui.showToast(
      updated.enabled
        ? `Neural reranker enabled (${updated.model_name})`
        : 'Neural reranker disabled (using RRF)',
      'success',
    );
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    savingRerank.value = false;
  }
}

async function saveEmbeddingConfig(rebuild = false) {
  savingEmb.value = true;
  try {
    const updated = await request<VectorConfigState>('/api/v1/memory/embeddings/config', {
      method: 'PUT',
      body: JSON.stringify({
        base_url: embBaseUrl.value.trim() || undefined,
        model_name: embModel.value.trim(),
        dimensions: Number(embDims.value) || 1024,
      }),
    });
    vectorState.value = updated;
    if (rebuild) {
      await request('/api/v1/memory/admin/rebuild-vectors', { method: 'POST' });
      ui.showToast('Saved embedding config & rebuilt vector index', 'success');
    } else {
      ui.showToast(`Updated embedding model to ${updated.model_name}`, 'success');
    }
    await loadAll();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    savingEmb.value = false;
  }
}

onMounted(() => void loadAll());
</script>

<template>
  <div class="stack">
    <div class="row-between">
      <div>
        <h2>Settings</h2>
        <p class="muted">Models, memory and inference configuration for Butler and specialist bots.</p>
      </div>
    </div>

    <div class="tabs" role="tablist">
      <button
        v-for="t in tabs"
        :key="t.id"
        class="tab"
        :class="{ active: activeTab === t.id }"
        role="tab"
        :aria-selected="activeTab === t.id"
        :data-testid="`settings-tab-${t.id}`"
        @click="activeTab = t.id"
      >
        {{ t.label }}
      </button>
    </div>

    <!-- ===================== Models ===================== -->
    <div v-if="activeTab === 'models'" class="stack">
      <div class="row-between">
        <div>
          <h3 class="section-title">Chat models</h3>
          <p class="muted" style="margin: 2px 0 0">
            {{ endpoints.length }} endpoint{{ endpoints.length === 1 ? '' : 's' }} configured
          </p>
        </div>
        <BaseButton v-if="!draft" variant="primary" size="sm" @click="startAdd">+ Add endpoint</BaseButton>
      </div>

      <BaseCard v-if="draft && draft.isNew" class="stack">
        <strong>New LLM endpoint</strong>
        <div class="grid-2">
          <BaseInput v-model="draft.id" label="Endpoint ID" placeholder="mac-mini-omlx" monospace :error="draftErrors.id" />
          <BaseInput v-model="draft.display_name" label="Display name" placeholder="Mac mini (oMLX)" />
        </div>
        <BaseInput v-model="draft.base_url" label="Base URL" placeholder="http://192.168.0.8:8000/v1" monospace :error="draftErrors.base_url" />
        <div class="grid-2">
          <BaseInput v-model="draft.default_model" label="Default model" monospace :error="draftErrors.default_model" />
          <BaseInput v-model="draft.api_key" label="API key (stored encrypted in Vault)" type="password" />
        </div>
        <p class="muted" style="margin: 0">Save first, then use “Test connection” to pick a model from the server.</p>
        <div class="row">
          <BaseButton variant="primary" size="sm" :loading="saving" @click="saveDraft">Save endpoint</BaseButton>
          <BaseButton size="sm" @click="cancelEdit">Cancel</BaseButton>
        </div>
      </BaseCard>

      <BaseCard v-if="endpoints.length === 0 && !draft">
        <p class="muted">No LLM endpoints yet. Add one to let Butler talk to a model.</p>
      </BaseCard>

      <BaseCard v-for="ep in endpoints" :key="ep.id" class="stack">
        <!-- view mode -->
        <template v-if="!draft || draft.isNew || draft.id !== ep.id">
          <div class="row-between">
            <div class="row" style="flex-wrap: wrap">
              <strong>{{ ep.display_name }}</strong>
              <BaseBadge tone="neutral">{{ ep.id }}</BaseBadge>
              <BaseBadge v-if="isMaster(ep)" tone="online">Default · Butler</BaseBadge>
              <BaseBadge v-if="isSpecialist(ep)" tone="working">Default · Bots</BaseBadge>
            </div>
            <BaseBadge tone="neutral">{{ ep.provider_type }}</BaseBadge>
          </div>
          <div class="mono muted">{{ ep.base_url }} · {{ ep.default_model }}</div>

          <div v-if="discoveredModels[ep.id]?.length" class="row">
            <label class="field-label">Model</label>
            <select
              class="model-select mono"
              :value="ep.default_model"
              @change="pickModel(ep, ($event.target as HTMLSelectElement).value)"
            >
              <option v-if="!discoveredModels[ep.id].includes(ep.default_model)" :value="ep.default_model">
                {{ ep.default_model }} (not on server)
              </option>
              <option v-for="m in discoveredModels[ep.id]" :key="m" :value="m">{{ m }}</option>
            </select>
          </div>

          <div class="row" style="flex-wrap: wrap">
            <BaseButton size="sm" :loading="testing[ep.id]" @click="testConnection(ep.id)">Test connection</BaseButton>
            <BaseButton size="sm" @click="startEdit(ep)">Edit</BaseButton>
            <BaseButton size="sm" :loading="applying[ep.id]" @click="applyToAll(ep)">Apply to all agents</BaseButton>
            <BaseButton v-if="!isMaster(ep)" size="sm" @click="setDefault(ep, 'master')">Set default for Butler</BaseButton>
            <BaseButton v-if="!isSpecialist(ep)" size="sm" @click="setDefault(ep, 'specialist')">Set default for bots</BaseButton>
          </div>
        </template>

        <!-- edit mode -->
        <template v-else>
          <strong>Edit {{ ep.display_name }}</strong>
          <div class="grid-2">
            <BaseInput v-model="draft.id" label="Endpoint ID" monospace disabled />
            <BaseInput v-model="draft.display_name" label="Display name" />
          </div>
          <BaseInput v-model="draft.base_url" label="Base URL" monospace :error="draftErrors.base_url" />
          <div class="grid-2">
            <div class="stack" style="gap: var(--space-1)">
              <span class="field-label">Default model</span>
              <select
                v-if="modelOptions.length"
                v-model="draft.default_model"
                class="model-select mono"
              >
                <option v-for="m in modelOptions" :key="m" :value="m">{{ m }}</option>
              </select>
              <BaseInput v-else v-model="draft.default_model" monospace :error="draftErrors.default_model" />
            </div>
            <BaseInput
              v-model="draft.api_key"
              label="API key"
              type="password"
              placeholder="Leave blank to keep current key"
            />
          </div>
          <div class="row" style="flex-wrap: wrap">
            <BaseButton size="sm" :loading="testing[draft.id]" @click="testConnection(draft.id)">Test connection &amp; load models</BaseButton>
          </div>
          <div class="row">
            <BaseButton variant="primary" size="sm" :loading="saving" @click="saveDraft">Save changes</BaseButton>
            <BaseButton size="sm" @click="cancelEdit">Cancel</BaseButton>
          </div>
        </template>
      </BaseCard>

      <!-- Memory models (embeddings + reranker) -->
      <div>
        <h3 class="section-title">Memory models</h3>
        <p class="muted" style="margin: 2px 0 0">Embedding and reranking models used by Memory search.</p>
      </div>
      <BaseCard class="stack">
        <div class="row-between">
          <div>
            <strong>Embeddings (vector index)</strong>
            <p class="muted" style="margin: 2px 0 0">
              Remote oMLX / OpenAI-compatible <code>/v1/embeddings</code> model used by Memory search.
            </p>
          </div>
          <div v-if="vectorState" class="row">
            <BaseBadge tone="online">{{ vectorState.model_name }}</BaseBadge>
            <BaseBadge tone="neutral">{{ vectorState.dimensions }}d · {{ vectorState.total_vectors }} vectors</BaseBadge>
          </div>
        </div>
        <div class="grid-3">
          <BaseInput v-model="embBaseUrl" label="Base URL" placeholder="http://192.168.0.8:8000/v1" monospace />
          <BaseInput v-model="embModel" label="Model" placeholder="BAAI/bge-m3" monospace />
          <BaseInput v-model="embDims" label="Dimensions" placeholder="1024" monospace />
        </div>
        <div class="row">
          <BaseButton variant="primary" size="sm" :loading="savingEmb" @click="saveEmbeddingConfig(false)">Save</BaseButton>
          <BaseButton size="sm" :loading="savingEmb" @click="saveEmbeddingConfig(true)">Save &amp; rebuild vectors</BaseButton>
        </div>
      </BaseCard>

      <BaseCard class="stack">
        <div class="row-between">
          <div>
            <strong>Neural reranker (opt-in)</strong>
            <p class="muted" style="margin: 2px 0 0">
              Cross-encoder reranking via <code>POST /v1/rerank</code> over top-K hybrid hits. Falls back to RRF if unreachable.
            </p>
          </div>
          <div v-if="rerankState" class="row">
            <BaseBadge :tone="rerankState.enabled ? 'online' : 'offline'">
              {{ rerankState.enabled ? 'Enabled' : 'Disabled' }}
            </BaseBadge>
            <BaseBadge tone="neutral">top-{{ rerankState.top_k }}</BaseBadge>
          </div>
        </div>
        <label class="toggle-check">
          <input v-model="rerankEnabled" type="checkbox" data-testid="reranker-enabled-toggle" />
          <span>Enable neural reranking for Memory search</span>
        </label>
        <div class="grid-3">
          <BaseInput v-model="rerankBaseUrl" label="Base URL" placeholder="http://192.168.0.8:8000/v1" monospace />
          <BaseInput v-model="rerankModel" label="Model" placeholder="BAAI/bge-reranker-v2-m3" monospace />
          <BaseInput v-model="rerankTopK" label="Top-K" placeholder="20" monospace />
        </div>
        <div class="row">
          <BaseButton variant="primary" size="sm" :loading="savingRerank" data-testid="save-reranker-btn" @click="saveRerankerConfig">
            Save
          </BaseButton>
        </div>
      </BaseCard>
    </div>

    <div v-else-if="activeTab === 'people' && auth.isOwner" class="stack" data-testid="people-panel">
      <BaseCard class="stack">
        <div>
          <h3 class="section-title">Household Person Accounts</h3>
          <p class="muted">
            Adults see all shared and adult data; Children see only shared family data and their own.
          </p>
        </div>

        <div class="stack" data-testid="people-list">
          <div v-for="u in users" :key="u.id" class="row-between" style="padding: 8px 0; border-bottom: 1px solid var(--border-subtle)">
            <div class="row">
              <strong>{{ u.display_name }}</strong>
              <code class="muted">@{{ u.username }}</code>
              <BaseBadge :tone="u.role === 'owner' ? 'online' : u.role === 'adult' ? 'neutral' : 'approval'">
                {{ u.role }}
              </BaseBadge>
              <BaseBadge v-if="!u.is_active" tone="offline">inactive</BaseBadge>
            </div>
            <div class="row">
              <BaseButton v-if="u.is_active" variant="ghost" size="sm" @click="generateUserQr(u)">
                Pair Device
              </BaseButton>
              <BaseButton
                v-if="u.id !== 'usr_primary'"
                variant="ghost"
                size="sm"
                @click="toggleUserActive(u)"
              >
                {{ u.is_active ? 'Deactivate' : 'Activate' }}
              </BaseButton>
            </div>
          </div>
        </div>

        <div v-if="pairPreview" class="stack" style="padding: 12px; border: 1px solid var(--border-subtle); border-radius: var(--radius-sm)">
          <div class="row-between">
            <strong>Device Pairing Code for {{ pairPreview.display_name }} (60s)</strong>
            <BaseButton variant="ghost" size="sm" @click="pairPreview = null">Dismiss</BaseButton>
          </div>
          <code style="word-break: break-all">{{ JSON.stringify({ base_url: pairPreview.base_url, pair_code: pairPreview.pair_code }) }}</code>
        </div>
      </BaseCard>

      <BaseCard class="stack">
        <h3 class="section-title">Add Person</h3>
        <div class="grid-3">
          <BaseInput v-model="newUser.display_name" label="Display Name" placeholder="Sam" />
          <BaseInput v-model="newUser.username" label="Username" placeholder="sam" monospace />
          <BaseInput v-model="newUser.password" label="Password" type="password" placeholder="••••••" />
        </div>
        <div class="row-between">
          <label class="row">
            <span class="muted">Role</span>
            <select v-model="newUser.role" class="model-select">
              <option value="adult">Adult (sees all household data)</option>
              <option value="child">Child (shared + own data only)</option>
            </select>
          </label>
          <BaseButton variant="primary" size="sm" :loading="creatingUser" @click="createUser">
            Create Account
          </BaseButton>
        </div>
      </BaseCard>
    </div>
  </div>
</template>

<style scoped>
.tabs {
  display: flex;
  gap: var(--space-1);
  border-bottom: 1px solid var(--border-subtle);
}
.tab {
  background: none;
  border: none;
  border-bottom: 2px solid transparent;
  padding: var(--space-2) var(--space-4);
  color: var(--text-secondary);
  font-size: var(--text-sm);
  cursor: pointer;
}
.tab:hover {
  color: var(--text-primary);
}
.tab.active {
  color: var(--text-primary);
  border-bottom-color: var(--accent-primary);
  font-weight: 600;
}
.section-title {
  margin: 0;
  font-size: var(--text-md, 1rem);
}
.model-select {
  min-width: 260px;
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  background: var(--bg-canvas);
  color: var(--text-primary);
  font-size: var(--text-sm);
  transition: border-color var(--transition-fast);
}
.model-select:focus {
  outline: none;
  border-color: var(--accent-primary);
}
.toggle-check {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--text-sm);
  color: var(--text-primary);
  cursor: pointer;
}
.grid-3 {
  display: grid;
  grid-template-columns: 1.4fr 1fr 0.6fr;
  gap: var(--space-3);
}
@media (max-width: 900px) {
  .grid-3 {
    grid-template-columns: 1fr;
  }
}
</style>
