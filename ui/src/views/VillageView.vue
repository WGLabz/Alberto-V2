<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import BaseCard from '@/components/base/BaseCard.vue';
import BaseDrawer from '@/components/base/BaseDrawer.vue';
import BotVillageMap from '@/village/BotVillageMap.vue';
import { useApi } from '@/composables/useApi';
import { useUiStore } from '@/stores/ui';
import { useVillageWs, type VillageAgent } from '@/composables/useVillageWs';

interface LlmEndpoint {
  id: string;
  display_name: string;
  default_model: string;
}

const router = useRouter();
const { request } = useApi();
const ui = useUiStore();
const ws = useVillageWs();

const agents = ref<VillageAgent[]>([]);
const pendingAgentIds = ref<Set<string>>(new Set());
const endpoints = ref<LlmEndpoint[]>([]);
const models = ref<string[]>([]);
const selectedAgent = ref<VillageAgent | null>(null);
const selectedEndpointId = ref('');
const selectedModel = ref('');
const loading = ref(true);
const saving = ref(false);

async function loadBootstrap() {
  loading.value = true;
  try {
    const [agentRes, boot, eps] = await Promise.all([
      request<{ items: VillageAgent[] }>('/api/v1/agents'),
      request<{
        pending_approvals: Array<{ agent_id: string }>;
      }>('/api/v1/bootstrap'),
      request<{ items: LlmEndpoint[] }>('/api/v1/llm-endpoints'),
    ]);
    agents.value = agentRes.items;
    pendingAgentIds.value = new Set(boot.pending_approvals.map((a) => a.agent_id));
    endpoints.value = eps.items;
    if (eps.items.length > 0 && !selectedEndpointId.value) {
      selectedEndpointId.value = eps.items[0].id;
      selectedModel.value = eps.items[0].default_model;
    }
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    loading.value = false;
  }
}

// Live-sync bot status flips from Village WS without requiring manual Refresh
watch(
  () => ws.events.value[0],
  (ev) => {
    if (ev?.type === 'bot.status_changed') {
      const id = String(ev.data.agent_id ?? '');
      const status = String(ev.data.status ?? 'online');
      agents.value = agents.value.map((a) => (a.id === id ? { ...a, status } : a));
      if (selectedAgent.value?.id === id) {
        selectedAgent.value = { ...selectedAgent.value, status };
      }
    }
  },
);

async function discoverModels(endpointId: string) {
  if (!endpointId) return;
  try {
    const res = await request<{ models: string[] }>(
      `/api/v1/llm-endpoints/${encodeURIComponent(endpointId)}/models`,
    );
    models.value = res.models;
    if (res.models.length > 0 && !res.models.includes(selectedModel.value)) {
      selectedModel.value = res.models[0];
    }
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

function openDrawer(agent: VillageAgent) {
  selectedAgent.value = agent;
  if (selectedEndpointId.value) void discoverModels(selectedEndpointId.value);
}

async function saveRuntime() {
  if (!selectedAgent.value) return;
  saving.value = true;
  try {
    await request(`/api/v1/agents/${encodeURIComponent(selectedAgent.value.id)}/runtime`, {
      method: 'PATCH',
      body: JSON.stringify({
        llm_endpoint_id: selectedEndpointId.value,
        model_name: selectedModel.value,
      }),
    });
    ui.showToast(`Updated ${selectedAgent.value.name} model`, 'success');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    saving.value = false;
  }
}

async function restartBot() {
  if (!selectedAgent.value) return;
  saving.value = true;
  try {
    await request(`/api/v1/agents/${encodeURIComponent(selectedAgent.value.id)}/restart`, {
      method: 'POST',
    });
    ui.showToast(`Restarted ${selectedAgent.value.name}`, 'success');
    await loadBootstrap();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    saving.value = false;
  }
}

const badgeTone = computed(() => {
  const st = selectedAgent.value?.status;
  if (st === 'online') return 'online';
  if (st === 'working') return 'working';
  if (st === 'input_required') return 'approval';
  return 'offline';
});

onMounted(() => void loadBootstrap());
</script>

<template>
  <div class="stack">
    <div class="row-between">
      <div>
        <h2>Bot Village</h2>
        <p class="muted">Star topology: Butler Town Square orchestrates isolated specialist cottages.</p>
      </div>
      <BaseButton size="sm" @click="loadBootstrap">Refresh</BaseButton>
    </div>

    <div v-if="loading" class="skeleton" style="height: 360px" />
    <BotVillageMap
      v-else
      :agents="agents"
      :pending-agent-ids="pendingAgentIds"
      @select="openDrawer"
    />

    <div class="grid-auto">
      <BaseCard
        v-for="a in agents"
        :key="a.id"
        interactive
        @click="openDrawer(a)"
      >
        <div class="row-between">
          <strong>{{ a.name }}</strong>
          <BaseBadge :tone="a.status === 'online' ? 'online' : a.status === 'working' ? 'working' : 'offline'">
            {{ a.status }}
          </BaseBadge>
        </div>
        <p class="muted" style="margin-top: 4px">{{ a.summary || a.role }}</p>
      </BaseCard>
    </div>

    <BaseDrawer
      :open="Boolean(selectedAgent)"
      :title="selectedAgent?.name ?? 'Villager'"
      @close="selectedAgent = null"
    >
      <div v-if="selectedAgent" class="stack">
        <div class="row-between">
          <span class="mono muted">{{ selectedAgent.id }}</span>
          <BaseBadge :tone="badgeTone">{{ selectedAgent.status }}</BaseBadge>
        </div>
        <p class="muted">{{ selectedAgent.summary || 'Specialist agent in Alberto star topology.' }}</p>

        <div class="row">
          <BaseButton
            variant="primary"
            size="sm"
            @click="router.push({ name: 'chat', query: { agent: selectedAgent.id } })"
          >
            Direct 0-Hop Chat
          </BaseButton>
          <BaseButton size="sm" :loading="saving" @click="restartBot">Restart Bot</BaseButton>
        </div>

        <BaseCard elevated class="stack">
          <strong>Per-Bot LLM Endpoint & Model</strong>
          <label class="stack" style="gap: 4px">
            <span class="muted">Endpoint</span>
            <select
              v-model="selectedEndpointId"
              class="select-input"
              @change="discoverModels(selectedEndpointId)"
            >
              <option v-for="ep in endpoints" :key="ep.id" :value="ep.id">
                {{ ep.display_name }} ({{ ep.id }})
              </option>
            </select>
          </label>
          <label class="stack" style="gap: 4px">
            <span class="muted">Model</span>
            <select v-model="selectedModel" class="select-input mono">
              <option v-if="models.length === 0 && selectedModel" :value="selectedModel">
                {{ selectedModel }}
              </option>
              <option v-for="m in models" :key="m" :value="m">{{ m }}</option>
            </select>
          </label>
          <BaseButton variant="primary" size="sm" :loading="saving" @click="saveRuntime">
            Save Model Binding
          </BaseButton>
        </BaseCard>
      </div>
    </BaseDrawer>
  </div>
</template>

<style scoped>
.select-input {
  width: 100%;
  padding: var(--space-2);
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-canvas);
  color: var(--text-primary);
  font-size: var(--text-sm);
}
</style>
