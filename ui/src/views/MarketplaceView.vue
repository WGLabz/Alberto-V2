<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue';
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

interface ProviderFieldSpec {
  key: string;
  label: string;
  placeholder: string;
  required: boolean;
  secret: boolean;
  help_text: string;
}

interface ProviderPreset {
  provider_id: string;
  name: string;
  description: string;
  icon: string;
  category: string;
  trust_zone: string;
  auth_method: string;
  optional: boolean;
  multi_instance: boolean;
  default_display_label: string;
  default_transport: 'http' | 'stdio';
  default_url: string | null;
  default_command: string | null;
  default_args: string[];
  default_headers: Record<string, string>;
  default_env: Record<string, string>;
  config_fields: ProviderFieldSpec[];
  secret_fields: ProviderFieldSpec[];
  setup_hint: string;
}

const { request } = useApi();
const ui = useUiStore();

const integrations = ref<IntegrationRow[]>([]);
const presets = ref<ProviderPreset[]>([]);
const selectedPresetId = ref<string>('custom_mcp');
const busy = ref(false);

const providerId = ref('custom_mcp');
const displayLabel = ref('Custom MCP');
const mcpUrl = ref('http://127.0.0.1:8101/mcp');
const configValues = reactive<Record<string, string>>({});
const secretValues = reactive<Record<string, string>>({});

const selectedPreset = computed<ProviderPreset | null>(
  () => presets.value.find((p) => p.provider_id === selectedPresetId.value) ?? null,
);

function resetDynamicFields() {
  for (const key of Object.keys(configValues)) {
    delete configValues[key];
  }
  for (const key of Object.keys(secretValues)) {
    delete secretValues[key];
  }
}

function selectPreset(preset: ProviderPreset) {
  selectedPresetId.value = preset.provider_id;
  providerId.value = preset.provider_id;
  displayLabel.value = preset.default_display_label;
  mcpUrl.value = preset.default_url ?? '';
  resetDynamicFields();
  for (const field of preset.config_fields) {
    configValues[field.key] = '';
  }
  for (const field of preset.secret_fields) {
    secretValues[field.key] = '';
  }
}

async function loadIntegrations() {
  try {
    const res = await request<{ items: IntegrationRow[] }>('/api/v1/integrations');
    integrations.value = res.items;
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function loadCatalog() {
  try {
    const res = await request<{ items: ProviderPreset[] }>('/api/v1/integrations/catalog');
    presets.value = res.items;
    if (res.items.length > 0 && !presets.value.some((p) => p.provider_id === selectedPresetId.value)) {
      selectPreset(res.items[0]);
    }
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function connectIntegration() {
  busy.value = true;
  try {
    const preset = selectedPreset.value;
    const cleanConfig: Record<string, string> = {};
    for (const [k, v] of Object.entries(configValues)) {
      if (v.trim()) cleanConfig[k] = v.trim();
    }
    const cleanSecrets: Record<string, string> = {};
    for (const [k, v] of Object.entries(secretValues)) {
      if (v.trim()) cleanSecrets[k] = v.trim();
    }

    const body: Record<string, unknown> = {
      provider_id: providerId.value.trim(),
      display_label: displayLabel.value.trim(),
      config_values: cleanConfig,
      secrets: cleanSecrets,
    };

    if (preset && preset.provider_id === providerId.value.trim()) {
      body.url_override = mcpUrl.value.trim() || undefined;
    } else {
      body.server_cfg = {
        server_id: providerId.value.trim() || 'custom_mcp',
        transport: 'http',
        url: mcpUrl.value.trim(),
        env: cleanConfig,
      };
    }

    const res = await request<{ agent_id: string }>('/api/v1/integrations', {
      method: 'POST',
      idempotent: true,
      body: JSON.stringify(body),
    });
    for (const key of Object.keys(secretValues)) {
      secretValues[key] = '';
    }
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

onMounted(() => {
  void loadCatalog();
  void loadIntegrations();
});
</script>

<template>
  <div class="stack">
    <div class="row-between">
      <div>
        <h2>Marketplace — Specialist Integrations</h2>
        <p class="muted">
          Pick a built-in provider preset or custom MCP server — each connected instance provisions one isolated specialist bot.
        </p>
      </div>
      <BaseBadge tone="neutral">{{ integrations.length }} connected</BaseBadge>
    </div>

    <section v-if="presets.length > 0" class="stack">
      <div class="row-between">
        <strong>Built-In Provider Presets</strong>
        <span class="muted">{{ presets.length }} templates</span>
      </div>
      <div class="preset-grid">
        <BaseCard
          v-for="preset in presets"
          :key="preset.provider_id"
          class="preset-card"
          :class="{ 'is-selected': selectedPresetId === preset.provider_id }"
        >
          <div class="row-between">
            <strong>{{ preset.name }}</strong>
            <div class="row">
              <BaseBadge v-if="preset.optional" tone="neutral">Optional</BaseBadge>
              <BaseBadge :tone="preset.trust_zone === 'untrusted_input' ? 'approval' : 'online'">
                {{ preset.category }}
              </BaseBadge>
            </div>
          </div>
          <p class="muted preset-desc">{{ preset.description }}</p>
          <div class="row-between preset-footer">
            <span class="muted mono">{{ preset.auth_method }}</span>
            <BaseButton
              :variant="selectedPresetId === preset.provider_id ? 'primary' : 'secondary'"
              size="sm"
              @click="selectPreset(preset)"
            >
              {{ selectedPresetId === preset.provider_id ? 'Selected' : 'Configure' }}
            </BaseButton>
          </div>
        </BaseCard>
      </div>
    </section>

    <div class="grid-2">
      <div class="stack">
        <strong>Connected Integrations</strong>
        <BaseCard v-if="integrations.length === 0">
          <p class="muted">No integrations connected yet — pick a preset or enter an MCP URL to provision a bot.</p>
        </BaseCard>
        <BaseCard v-for="item in integrations" :key="item.id" class="stack">
          <div class="row-between">
            <strong>{{ item.display_label }}</strong>
            <BaseBadge :tone="item.status === 'active' ? 'online' : 'approval'">{{ item.status }}</BaseBadge>
          </div>
          <div class="muted mono">{{ item.provider_id }} → {{ item.agent_id }}</div>
          <div class="row">
            <BaseButton
              v-if="item.agent_id && item.status !== 'active'"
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
        <div class="row-between">
          <strong>{{ selectedPreset ? `Configure ${selectedPreset.name}` : 'Connect MCP Integration' }}</strong>
          <BaseBadge v-if="selectedPreset" :tone="selectedPreset.trust_zone === 'untrusted_input' ? 'approval' : 'neutral'">
            {{ selectedPreset.trust_zone }}
          </BaseBadge>
        </div>
        <p v-if="selectedPreset?.setup_hint" class="muted preset-hint">{{ selectedPreset.setup_hint }}</p>

        <BaseInput v-model="providerId" label="Provider ID" placeholder="gmail / google_calendar / home_assistant" monospace />
        <BaseInput v-model="displayLabel" label="Display Label" placeholder="Personal Gmail" />
        <BaseInput v-model="mcpUrl" label="MCP Streamable HTTP URL" placeholder="http://127.0.0.1:8101/mcp" monospace />

        <BaseInput
          v-for="field in selectedPreset?.config_fields ?? []"
          :key="`cfg-${field.key}`"
          :model-value="configValues[field.key] ?? ''"
          :label="field.label"
          :placeholder="field.placeholder"
          :hint="field.help_text"
          @update:model-value="(val) => (configValues[field.key] = val)"
        />

        <BaseInput
          v-for="field in selectedPreset?.secret_fields ?? []"
          :key="`sec-${field.key}`"
          type="password"
          :model-value="secretValues[field.key] ?? ''"
          :label="`${field.label}${field.required ? ' *' : ''}`"
          :placeholder="field.placeholder"
          :hint="field.help_text || 'Encrypted in vault.db'"
          monospace
          @update:model-value="(val) => (secretValues[field.key] = val)"
        />

        <BaseButton variant="primary" :loading="busy" @click="connectIntegration">
          Discover Tools &amp; Provision Bot
        </BaseButton>
      </BaseCard>
    </div>
  </div>
</template>

<style scoped>
.preset-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: var(--space-3);
}
.preset-card {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  transition: border-color var(--transition-fast);
}
.preset-card.is-selected {
  border-color: var(--accent-primary);
}
.preset-desc {
  font-size: var(--text-xs);
  line-height: 1.4;
  flex: 1;
}
.preset-footer {
  margin-top: var(--space-1);
}
.preset-hint {
  font-size: var(--text-xs);
}
</style>
