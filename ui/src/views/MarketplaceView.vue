<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue';
import { Plug, Plus, Power, Search, Store, Trash2 } from 'lucide-vue-next';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import BaseCard from '@/components/base/BaseCard.vue';
import BaseInput from '@/components/base/BaseInput.vue';
import BaseModal from '@/components/base/BaseModal.vue';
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
const loading = ref(true);
const busy = ref(false);

const search = ref('');
const activeCategory = ref<string>('all');

// Connect modal state
const connectOpen = ref(false);
const activePreset = ref<ProviderPreset | null>(null);
const providerId = ref('custom_mcp');
const displayLabel = ref('Custom MCP');
const mcpUrl = ref('http://127.0.0.1:8101/mcp');
const configValues = reactive<Record<string, string>>({});
const secretValues = reactive<Record<string, string>>({});

// Disconnect confirmation modal
const disconnectTarget = ref<IntegrationRow | null>(null);

const categories = computed(() => {
  const set = new Set<string>();
  for (const p of presets.value) {
    if (p.category) set.add(p.category);
  }
  return ['all', ...Array.from(set)];
});

const filteredPresets = computed(() => {
  const q = search.value.trim().toLowerCase();
  return presets.value.filter((p) => {
    if (activeCategory.value !== 'all' && p.category !== activeCategory.value) return false;
    if (!q) return true;
    return (
      p.name.toLowerCase().includes(q) ||
      p.description.toLowerCase().includes(q) ||
      p.category.toLowerCase().includes(q)
    );
  });
});

function connectedCountFor(pid: string): number {
  return integrations.value.filter((i) => i.provider_id === pid).length;
}

function resetDynamicFields() {
  for (const key of Object.keys(configValues)) delete configValues[key];
  for (const key of Object.keys(secretValues)) delete secretValues[key];
}

function openPresetModal(preset: ProviderPreset) {
  activePreset.value = preset;
  providerId.value = preset.provider_id;
  displayLabel.value = preset.default_display_label;
  mcpUrl.value = preset.default_url ?? '';
  resetDynamicFields();
  for (const field of preset.config_fields) configValues[field.key] = '';
  for (const field of preset.secret_fields) secretValues[field.key] = '';
  connectOpen.value = true;
}

function openCustomModal() {
  activePreset.value = null;
  providerId.value = 'custom_mcp';
  displayLabel.value = 'Custom MCP';
  mcpUrl.value = 'http://127.0.0.1:8101/mcp';
  resetDynamicFields();
  connectOpen.value = true;
}

async function loadAll() {
  loading.value = true;
  try {
    const [cat, ints] = await Promise.all([
      request<{ items: ProviderPreset[] }>('/api/v1/integrations/catalog'),
      request<{ items: IntegrationRow[] }>('/api/v1/integrations'),
    ]);
    presets.value = cat.items ?? [];
    integrations.value = ints.items ?? [];
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    loading.value = false;
  }
}

async function connectIntegration() {
  busy.value = true;
  try {
    const preset = activePreset.value;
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
    for (const key of Object.keys(secretValues)) secretValues[key] = '';
    connectOpen.value = false;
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

async function confirmDisconnect() {
  if (!disconnectTarget.value) return;
  busy.value = true;
  try {
    await request(`/api/v1/integrations/${encodeURIComponent(disconnectTarget.value.id)}`, {
      method: 'DELETE',
    });
    disconnectTarget.value = null;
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
  <div class="marketplace-page stack">
    <div class="page-header">
      <div>
        <div class="row">
          <h1 class="page-header-title">Marketplace</h1>
          <BaseBadge tone="neutral">{{ integrations.length }} Connected</BaseBadge>
        </div>
        <p class="page-header-sub">
          Connect external services or custom MCP servers — each instance provisions one isolated specialist bot.
        </p>
      </div>
      <BaseButton variant="primary" size="sm" @click="openCustomModal">
        <Plus :size="14" />
        Custom MCP
      </BaseButton>
    </div>

    <!-- Connected Integrations Strip -->
    <section v-if="integrations.length > 0" class="stack">
      <div class="row-between">
        <strong class="section-label">Connected Instances</strong>
        <span class="muted">{{ integrations.length }} active</span>
      </div>
      <div class="grid-auto">
        <BaseCard v-for="item in integrations" :key="item.id" class="connected-card stack">
          <div class="row-between">
            <strong>{{ item.display_label }}</strong>
            <BaseBadge :tone="item.status === 'active' ? 'online' : 'approval'">
              {{ item.status }}
            </BaseBadge>
          </div>
          <div class="mono muted" style="font-size: 12px">
            {{ item.provider_id }} · {{ item.agent_id }}
          </div>
          <div class="row card-actions">
            <BaseButton
              v-if="item.status !== 'active'"
              variant="primary"
              size="sm"
              :loading="busy"
              @click="activateBot(item.agent_id)"
            >
              <Power :size="13" />
              Activate
            </BaseButton>
            <BaseButton variant="ghost" size="sm" @click="disconnectTarget = item">
              <Trash2 :size="13" />
              Disconnect
            </BaseButton>
          </div>
        </BaseCard>
      </div>
    </section>

    <!-- Catalog Filter Toolbar -->
    <div class="row-between toolbar">
      <div class="chip-row">
        <button
          v-for="cat in categories"
          :key="cat"
          type="button"
          class="filter-chip"
          :class="{ active: activeCategory === cat }"
          @click="activeCategory = cat"
        >
          {{ cat === 'all' ? 'All Providers' : cat }}
        </button>
      </div>
      <div class="search-box">
        <Search :size="14" class="search-ic" />
        <BaseInput v-model="search" placeholder="Search integrations..." />
      </div>
    </div>

    <!-- Provider Catalog Grid -->
    <div v-if="loading && presets.length === 0" class="grid-auto">
      <div class="skeleton" style="height: 150px" />
      <div class="skeleton" style="height: 150px" />
      <div class="skeleton" style="height: 150px" />
    </div>

    <BaseCard v-else-if="filteredPresets.length === 0" padding="lg">
      <div class="empty-state">
        <Store :size="26" />
        <p class="empty-state-title">No matching integrations</p>
        <p class="muted">Try a different search term or connect a Custom MCP server.</p>
      </div>
    </BaseCard>

    <div v-else class="grid-auto">
      <BaseCard v-for="preset in filteredPresets" :key="preset.provider_id" class="preset-card stack">
        <div class="row-between">
          <strong>{{ preset.name }}</strong>
          <BaseBadge :tone="preset.trust_zone === 'untrusted_input' ? 'approval' : 'neutral'">
            {{ preset.category }}
          </BaseBadge>
        </div>
        <p class="muted preset-desc">{{ preset.description }}</p>
        <div class="row-between preset-footer">
          <span class="mono muted" style="font-size: 11px">{{ preset.auth_method }}</span>
          <BaseButton variant="secondary" size="sm" @click="openPresetModal(preset)">
            <Plug :size="13" />
            {{ connectedCountFor(preset.provider_id) > 0 && preset.multi_instance ? 'Add Instance' : 'Connect' }}
          </BaseButton>
        </div>
      </BaseCard>
    </div>

    <!-- Connect / Provisioning Modal -->
    <BaseModal
      :open="connectOpen"
      :title="activePreset ? `Connect ${activePreset.name}` : 'Connect Custom MCP Server'"
      @close="connectOpen = false"
    >
      <form class="stack" @submit.prevent="connectIntegration">
        <p v-if="activePreset?.setup_hint" class="setup-hint muted">
          {{ activePreset.setup_hint }}
        </p>

        <BaseInput
          v-if="!activePreset"
          v-model="providerId"
          label="Provider ID"
          placeholder="custom_mcp"
          monospace
        />
        <BaseInput v-model="displayLabel" label="Display Label" placeholder="e.g. Work Gmail" />
        <BaseInput
          v-if="!activePreset || activePreset.default_transport === 'http'"
          v-model="mcpUrl"
          label="MCP Endpoint URL"
          placeholder="http://127.0.0.1:8101/mcp"
          monospace
        />

        <BaseInput
          v-for="field in activePreset?.config_fields ?? []"
          :key="field.key"
          v-model="configValues[field.key]"
          :label="field.label"
          :placeholder="field.placeholder"
          :hint="field.help_text"
        />

        <BaseInput
          v-for="field in activePreset?.secret_fields ?? []"
          :key="field.key"
          v-model="secretValues[field.key]"
          :label="field.label"
          :placeholder="field.placeholder"
          :hint="field.help_text"
          type="password"
        />

        <div class="row" style="justify-content: flex-end; margin-top: 8px">
          <BaseButton variant="ghost" size="sm" @click="connectOpen = false">Cancel</BaseButton>
          <BaseButton variant="primary" size="sm" type="submit" :loading="busy">
            Provision Specialist
          </BaseButton>
        </div>
      </form>
    </BaseModal>

    <!-- Destructive Disconnect Confirmation Modal -->
    <BaseModal
      :open="Boolean(disconnectTarget)"
      :title="`Disconnect ${disconnectTarget?.display_label ?? 'Integration'}`"
      destructive
      @close="disconnectTarget = null"
    >
      <div class="stack">
        <p>
          Disconnect <strong>{{ disconnectTarget?.display_label }}</strong> and stop its specialist bot
          (<span class="mono">{{ disconnectTarget?.agent_id }}</span>)?
        </p>
        <div class="row" style="justify-content: flex-end">
          <BaseButton variant="ghost" size="sm" @click="disconnectTarget = null">Cancel</BaseButton>
          <BaseButton variant="danger" size="sm" :loading="busy" @click="confirmDisconnect">
            Disconnect {{ disconnectTarget?.display_label }}
          </BaseButton>
        </div>
      </div>
    </BaseModal>
  </div>
</template>

<style scoped>
.marketplace-page {
  width: 100%;
  max-width: var(--page-max-width);
  margin: 0 auto;
}
.section-label {
  font-size: var(--text-sm);
  color: var(--text-secondary);
  text-transform: uppercase;
  letter-spacing: 0.04em;
}
.toolbar {
  flex-wrap: wrap;
}
.search-box {
  position: relative;
  min-width: 240px;
}
.search-ic {
  position: absolute;
  right: 10px;
  top: 50%;
  transform: translateY(-50%);
  color: var(--text-secondary);
  pointer-events: none;
}
.preset-card,
.connected-card {
  justify-content: space-between;
}
.preset-desc {
  flex: 1;
  line-height: 1.45;
}
.preset-footer,
.card-actions {
  padding-top: var(--space-2);
  border-top: 1px solid var(--border-subtle);
}
.setup-hint {
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  font-size: var(--text-xs);
  line-height: 1.45;
}
</style>
