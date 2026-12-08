<script setup lang="ts">
import { onMounted, ref } from 'vue';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import BaseCard from '@/components/base/BaseCard.vue';
import BaseInput from '@/components/base/BaseInput.vue';
import { useApi } from '@/composables/useApi';
import { useUiStore } from '@/stores/ui';

interface EndpointRow {
  id: string;
  display_name: string;
  provider_type: string;
  base_url: string;
  default_model: string;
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
const ui = useUiStore();

const endpoints = ref<EndpointRow[]>([]);
const discoveredModels = ref<Record<string, string[]>>({});
const busy = ref(false);

const epId = ref('');
const epName = ref('');
const epBaseUrl = ref('http://192.168.0.8:8000/v1');
const epModel = ref('gemma-4-12B-it-qat-4bit');
const epKey = ref('');

// Memory Embeddings config
const vectorState = ref<VectorConfigState | null>(null);
const embBaseUrl = ref('');
const embModel = ref('BAAI/bge-m3');
const embDims = ref('1024');
const savingEmb = ref(false);

// Memory Neural Reranker config (BKL-02)
const rerankState = ref<RerankerConfigState | null>(null);
const rerankEnabled = ref(false);
const rerankBaseUrl = ref('');
const rerankModel = ref('BAAI/bge-reranker-v2-m3');
const rerankTopK = ref('20');
const savingRerank = ref(false);

async function loadEndpoints() {
  try {
    const [res, vec, rrk] = await Promise.all([
      request<{ items: EndpointRow[] }>('/api/v1/llm-endpoints'),
      request<VectorConfigState>('/api/v1/memory/vectors?limit=1'),
      request<RerankerConfigState>('/api/v1/memory/reranker/config'),
    ]);
    endpoints.value = res.items;
    vectorState.value = vec;
    embModel.value = vec.model_name;
    embDims.value = String(vec.dimensions);
    if (!embBaseUrl.value && res.items.length > 0) {
      embBaseUrl.value = res.items[0].base_url;
    }
    rerankState.value = rrk;
    rerankEnabled.value = rrk.enabled;
    rerankBaseUrl.value = rrk.base_url || embBaseUrl.value;
    rerankModel.value = rrk.model_name || 'BAAI/bge-reranker-v2-m3';
    rerankTopK.value = String(rrk.top_k || 20);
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
    await loadEndpoints();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    savingEmb.value = false;
  }
}

async function saveEndpoint() {
  if (!epId.value.trim()) return;
  busy.value = true;
  try {
    await request('/api/v1/llm-endpoints', {
      method: 'POST',
      body: JSON.stringify({
        id: epId.value.trim(),
        display_name: epName.value.trim() || epId.value.trim(),
        provider_type: 'openai_compatible',
        base_url: epBaseUrl.value.trim(),
        default_model: epModel.value.trim(),
        api_key: epKey.value.trim() || undefined,
      }),
    });
    ui.showToast(`Saved endpoint ${epId.value}`, 'success');
    epId.value = '';
    epName.value = '';
    epKey.value = '';
    await loadEndpoints();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    busy.value = false;
  }
}

async function probeModels(id: string) {
  try {
    const res = await request<{ models: string[] }>(
      `/api/v1/llm-endpoints/${encodeURIComponent(id)}/models`,
    );
    discoveredModels.value[id] = res.models;
    ui.showToast(`Found ${res.models.length} models on ${id}`, 'success');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

onMounted(() => void loadEndpoints());
</script>

<template>
  <div class="stack">
    <div class="row-between">
      <div>
        <h2>Settings — LLM Endpoints</h2>
        <p class="muted">Configure local oMLX and cloud LLM providers available to Butler and specialist bots.</p>
      </div>
      <BaseBadge tone="neutral">{{ endpoints.length }} configured</BaseBadge>
    </div>

    <div class="grid-2">
      <div class="stack">
        <BaseCard v-if="endpoints.length === 0">
          <p class="muted">No LLM endpoints configured yet.</p>
        </BaseCard>
        <BaseCard v-for="ep in endpoints" :key="ep.id" class="stack">
          <div class="row-between">
            <strong>{{ ep.display_name }}</strong>
            <BaseBadge tone="online">{{ ep.provider_type }}</BaseBadge>
          </div>
          <div class="mono muted">{{ ep.base_url }} · {{ ep.default_model }}</div>
          <div class="row">
            <BaseButton size="sm" @click="probeModels(ep.id)">Discover /v1/models</BaseButton>
          </div>
          <div v-if="discoveredModels[ep.id]?.length" class="row model-tags">
            <BaseBadge v-for="m in discoveredModels[ep.id]" :key="m" tone="working">{{ m }}</BaseBadge>
          </div>
        </BaseCard>
      </div>

      <BaseCard class="stack">
        <strong>Add / Update LLM Endpoint</strong>
        <BaseInput v-model="epId" label="Endpoint ID" placeholder="mac-mini-omlx" monospace />
        <BaseInput v-model="epName" label="Display Name" placeholder="Mac mini 16GB (oMLX)" />
        <BaseInput v-model="epBaseUrl" label="Base URL" monospace />
        <BaseInput v-model="epModel" label="Default Model" monospace />
        <BaseInput v-model="epKey" label="API Key (stored encrypted in Vault)" type="password" />
        <BaseButton variant="primary" :loading="busy" @click="saveEndpoint">Save Endpoint</BaseButton>
      </BaseCard>
    </div>

    <BaseCard class="stack">
      <div class="row-between">
        <div>
          <strong>Memory Embeddings (Vector Index)</strong>
          <p class="muted" style="margin: 2px 0 0">
            Configure the remote oMLX / OpenAI-compatible <code>/v1/embeddings</code> model used by Memory search.
          </p>
        </div>
        <div v-if="vectorState" class="row">
          <BaseBadge tone="online">{{ vectorState.model_name }}</BaseBadge>
          <BaseBadge tone="neutral">{{ vectorState.dimensions }}d · {{ vectorState.total_vectors }} vectors</BaseBadge>
        </div>
      </div>

      <div class="grid-3">
        <BaseInput v-model="embBaseUrl" label="Embeddings Base URL" placeholder="http://192.168.1.50:8000/v1" monospace />
        <BaseInput v-model="embModel" label="Embedding Model" placeholder="BAAI/bge-m3" monospace />
        <BaseInput v-model="embDims" label="Dimensions" placeholder="1024" monospace />
      </div>

      <div class="row">
        <BaseButton variant="primary" size="sm" :loading="savingEmb" @click="saveEmbeddingConfig(false)">
          Save Embedding Config
        </BaseButton>
        <BaseButton variant="secondary" size="sm" :loading="savingEmb" @click="saveEmbeddingConfig(true)">
          Save &amp; Rebuild Vectors
        </BaseButton>
      </div>
    </BaseCard>

    <BaseCard class="stack">
      <div class="row-between">
        <div>
          <strong>Memory Neural Reranker (Opt-In)</strong>
          <p class="muted" style="margin: 2px 0 0">
            Optional cross-encoder reranking via Mac mini oMLX <code>POST /v1/rerank</code> over top-K hybrid RRF hits. Falls back to RRF if unreachable.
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
        <BaseInput v-model="rerankBaseUrl" label="Reranker Base URL" placeholder="http://192.168.1.50:8000/v1" monospace />
        <BaseInput v-model="rerankModel" label="Reranker Model" placeholder="BAAI/bge-reranker-v2-m3" monospace />
        <BaseInput v-model="rerankTopK" label="Top-K" placeholder="20" monospace />
      </div>

      <div class="row">
        <BaseButton
          variant="primary"
          size="sm"
          :loading="savingRerank"
          data-testid="save-reranker-btn"
          @click="saveRerankerConfig"
        >
          Save Reranker Config
        </BaseButton>
      </div>
    </BaseCard>
  </div>
</template>

<style scoped>
.model-tags {
  flex-wrap: wrap;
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
