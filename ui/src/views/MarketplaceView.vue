<script setup lang="ts">
import { onMounted, ref } from 'vue';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import BaseCard from '@/components/base/BaseCard.vue';
import BaseInput from '@/components/base/BaseInput.vue';
import { useApi } from '@/composables/useApi';
import { useUiStore } from '@/stores/ui';

interface IntegrationRow {
  id: string;
  provider_id: string;
  display_label: string;
  agent_id: string;
  status: string;
}

const { request } = useApi();
const ui = useUiStore();

const integrations = ref<IntegrationRow[]>([]);
const busy = ref(false);

const providerId = ref('tasks');
const displayLabel = ref('Personal Tasks');
const mcpUrl = ref('http://127.0.0.1:8101/mcp');

async function loadIntegrations() {
  try {
    const res = await request<{ items: IntegrationRow[] }>('/api/v1/integrations');
    integrations.value = res.items;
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
    await loadIntegrations();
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
    await loadIntegrations();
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
    await loadIntegrations();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    busy.value = false;
  }
}

onMounted(() => void loadIntegrations());
</script>

<template>
  <div class="stack">
    <div class="row-between">
      <div>
        <h2>Marketplace — Specialist Integrations</h2>
        <p class="muted">
          Connect external MCP servers — each connected integration instance provisions one isolated specialist bot.
        </p>
      </div>
      <BaseBadge tone="neutral">{{ integrations.length }} connected</BaseBadge>
    </div>

    <div class="grid-2">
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
