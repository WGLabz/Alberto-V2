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

interface IntegrationRow {
  id: string;
  provider_id: string;
  display_label: string;
  agent_id: string;
  status: string;
}

const { request } = useApi();
const ui = useUiStore();

const tab = ref<'llms' | 'integrations'>('llms');
const endpoints = ref<EndpointRow[]>([]);
const integrations = ref<IntegrationRow[]>([]);
const discoveredModels = ref<Record<string, string[]>>({});
const busy = ref(false);

// LLM form
const epId = ref('');
const epName = ref('');
const epBaseUrl = ref('http://192.168.0.8:8000/v1');
const epModel = ref('gemma-4-12B-it-qat-4bit');
const epKey = ref('');

// Integration form
const providerId = ref('tasks');
const displayLabel = ref('Personal Tasks');
const mcpUrl = ref('http://127.0.0.1:8101/mcp');

async function loadAll() {
  try {
    const [eps, ints] = await Promise.all([
      request<{ items: EndpointRow[] }>('/api/v1/llm-endpoints'),
      request<{ items: IntegrationRow[] }>('/api/v1/integrations'),
    ]);
    endpoints.value = eps.items;
    integrations.value = ints.items;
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
    await loadAll();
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

async function connectIntegration() {
  busy.value = true;
  try {
    const res = await request<{ agent_id: string }>('/api/v1/integrations', {
      method: 'POST',
      idempotent: true,
      body: JSON.stringify({
        provider_id: providerId.value.trim(),
        display_label: displayLabel.value.trim(),
        server_cfg: { transport: 'streamable_http', url: mcpUrl.value.trim() },
      }),
    });
    ui.showToast(`Provisioned ${res.agent_id} — ready to activate`, 'success');
    await loadAll();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    busy.value = false;
  }
}

async function activateBot(agentId: string) {
  busy.value = true;
  try {
    await request(`/api/v1/provisioning/${encodeURIComponent(agentId)}/activate`, {
      method: 'POST',
      idempotent: true,
    });
    ui.showToast(`Activated ${agentId}`, 'success');
    await loadAll();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    busy.value = false;
  }
}

async function disconnectIntegration(id: string) {
  busy.value = true;
  try {
    await request(`/api/v1/integrations/${encodeURIComponent(id)}`, { method: 'DELETE' });
    ui.showToast('Disconnected integration', 'info');
    await loadAll();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    busy.value = false;
  }
}

onMounted(() => void loadAll());
</script>

<template>
  <div class="stack">
    <div class="row-between">
      <div>
        <h2>Marketplace & LLM Endpoints</h2>
        <p class="muted">Configure local oMLX / cloud LLMs and connect isolated MCP specialist bots.</p>
      </div>
      <div class="row">
        <BaseButton :variant="tab === 'llms' ? 'primary' : 'secondary'" size="sm" @click="tab = 'llms'">
          LLM Endpoints ({{ endpoints.length }})
        </BaseButton>
        <BaseButton
          :variant="tab === 'integrations' ? 'primary' : 'secondary'"
          size="sm"
          @click="tab = 'integrations'"
        >
          Integrations ({{ integrations.length }})
        </BaseButton>
      </div>
    </div>

    <div v-if="tab === 'llms'" class="grid-2">
      <div class="stack">
        <BaseCard v-for="ep in endpoints" :key="ep.id" class="stack">
          <div class="row-between">
            <strong>{{ ep.display_name }}</strong>
            <BaseBadge tone="online">{{ ep.provider_type }}</BaseBadge>
          </div>
          <div class="mono muted">{{ ep.base_url }} · {{ ep.default_model }}</div>
          <div class="row">
            <BaseButton size="sm" @click="probeModels(ep.id)">Discover /v1/models</BaseButton>
          </div>
          <div v-if="discoveredModels[ep.id]?.length" class="row" style="flex-wrap: wrap">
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

    <div v-else class="grid-2">
      <div class="stack">
        <BaseCard v-if="integrations.length === 0">
          <p class="muted">No integrations connected yet — use the wizard to connect an MCP server.</p>
        </BaseCard>
        <BaseCard v-for="item in integrations" :key="item.id" class="stack">
          <div class="row-between">
            <strong>{{ item.display_label }}</strong>
            <BaseBadge :tone="item.status === 'active' ? 'online' : 'approval'">{{ item.status }}</BaseBadge>
          </div>
          <div class="muted mono">{{ item.provider_id }} → {{ item.agent_id }}</div>
          <div class="row">
            <BaseButton
              v-if="item.status !== 'active'"
              variant="primary"
              size="sm"
              :loading="busy"
              @click="activateBot(item.agent_id)"
            >
              Activate Bot
            </BaseButton>
            <BaseButton variant="danger" size="sm" :loading="busy" @click="disconnectIntegration(item.id)">
              Disconnect {{ item.display_label }}
            </BaseButton>
          </div>
        </BaseCard>
      </div>

      <BaseCard class="stack">
        <strong>Connect MCP Integration (Provisioning Wizard)</strong>
        <BaseInput v-model="providerId" label="Provider ID" placeholder="tasks / gmail / homeassistant" monospace />
        <BaseInput v-model="displayLabel" label="Display Label" placeholder="Personal Tasks" />
        <BaseInput v-model="mcpUrl" label="MCP Streamable HTTP URL" monospace />
        <BaseButton variant="primary" :loading="busy" @click="connectIntegration">
          Discover Tools & Provision Bot
        </BaseButton>
      </BaseCard>
    </div>
  </div>
</template>
