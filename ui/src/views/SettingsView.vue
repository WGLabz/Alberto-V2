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

async function loadEndpoints() {
  try {
    const res = await request<{ items: EndpointRow[] }>('/api/v1/llm-endpoints');
    endpoints.value = res.items;
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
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
  </div>
</template>

<style scoped>
.model-tags {
  flex-wrap: wrap;
}
</style>
