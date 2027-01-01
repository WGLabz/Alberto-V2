<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue';
import {
  ArrowLeft,
  Pencil,
  Plug,
  Plus,
  Power,
  RefreshCw,
  Search,
  Server,
  Store,
  Trash2,
} from 'lucide-vue-next';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import BaseCard from '@/components/base/BaseCard.vue';
import BaseDrawer from '@/components/base/BaseDrawer.vue';
import BaseInput from '@/components/base/BaseInput.vue';
import BaseModal from '@/components/base/BaseModal.vue';
import BaseSelect from '@/components/base/BaseSelect.vue';
import { useApi } from '@/composables/useApi';
import { useAuthStore } from '@/stores/auth';
import { useUiStore } from '@/stores/ui';

interface IntegrationRow {
  id: string;
  provider_id: string;
  display_label: string;
  agent_id: string;
  status: string;
}

interface DriftChangedDetail {
  tool_name: string;
  changes: string[];
  prev_class: string;
  new_class: string;
  prev_requires_approval: boolean | null;
  new_requires_approval: boolean;
}

interface DriftAddedDetail {
  tool_name: string;
  permission_class: string;
  quarantined: boolean;
  requires_approval: boolean;
}

interface IntegrationRefreshResult {
  integration_id: string;
  display_label: string;
  agent_id: string | null;
  drifted: boolean;
  previous_version: number;
  new_version: number;
  total_tools: number;
  added_tools: string[];
  removed_tools: string[];
  changed_tools: string[];
  changed_details: DriftChangedDetail[];
  added_details: DriftAddedDetail[];
  quarantined_tools: string[];
  proposed_prompt_version: number | null;
  invalidated_approvals: number;
  restarted: boolean;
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

// Add Integration Drawer state (2-step: 'browse' -> 'configure')
const addDrawerOpen = ref(false);
const drawerStep = ref<'browse' | 'configure'>('browse');
const search = ref('');
const activeCategory = ref<string>('all');

const activePreset = ref<ProviderPreset | null>(null);
const providerId = ref('custom_mcp');
const displayLabel = ref('Custom MCP');
const mcpUrl = ref('http://127.0.0.1:8101/mcp');
const configValues = reactive<Record<string, string>>({});
const secretValues = reactive<Record<string, string>>({});

// Custom MCP Authorization state
type CustomAuthType = 'none' | 'bearer' | 'api_key' | 'basic' | 'custom_headers' | 'oauth';
const customAuthType = ref<CustomAuthType>('none');
const haAuthMode = ref<'secret_url' | 'oauth'>('secret_url');
const haAuthModeOptions = [
  { value: 'secret_url', label: 'Secret URL (Recommended — Custom Component / Add-on)' },
  { value: 'oauth', label: 'OAuth 2.1 (ha-mcp-oauth)' },
];
const customBearerToken = ref('');
const customApiKeyHeader = ref('X-API-Key');
const customApiKeyValue = ref('');
const customBasicUser = ref('');
const customBasicPass = ref('');
const customHeaders = ref<Array<{ name: string; value: string; secret: boolean }>>([
  { name: '', value: '', secret: true },
]);

const customAuthOptions = [
  { value: 'none', label: 'None (No Auth)' },
  { value: 'oauth', label: 'OAuth 2.1 (MCP Auto-Discovery)' },
  { value: 'bearer', label: 'Bearer Token' },
  { value: 'api_key', label: 'API Key / App Key Header' },
  { value: 'basic', label: 'Basic Auth (Username & Password)' },
  { value: 'custom_headers', label: 'Custom Headers' },
];

function resetCustomAuth() {
  customAuthType.value = 'none';
  customBearerToken.value = '';
  customApiKeyHeader.value = 'X-API-Key';
  customApiKeyValue.value = '';
  customBasicUser.value = '';
  customBasicPass.value = '';
  customHeaders.value = [{ name: '', value: '', secret: true }];
}

function addCustomHeaderRow() {
  customHeaders.value.push({ name: '', value: '', secret: true });
}

function removeCustomHeaderRow(idx: number) {
  customHeaders.value.splice(idx, 1);
  if (customHeaders.value.length === 0) {
    customHeaders.value.push({ name: '', value: '', secret: true });
  }
}

// Disconnect confirmation modal
const disconnectTarget = ref<IntegrationRow | null>(null);

// Refresh / Drift Report modal
const refreshingId = ref<string | null>(null);
const driftReport = ref<IntegrationRefreshResult | null>(null);

// Household member ownership selector
const auth = useAuthStore();
const householdUsers = ref<Array<{ id: string; display_name: string; role: string }>>([]);
const ownerUserId = ref<string>('');

const ownerUserOptions = computed(() => [
  { value: '', label: 'Shared (Household)' },
  ...householdUsers.value.map((u) => ({
    value: u.id,
    label: `${u.display_name} (${u.role})`,
  })),
]);

function stagingSlugFor(label: string, fallback: string): string {
  return (
    (label || fallback)
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-|-$/g, '') || fallback
  );
}

function restoreStagedOAuth() {
  const supportsOAuth =
    activePreset.value?.auth_method === 'oauth2_pkce' ||
    (activePreset.value?.provider_id === 'home_assistant' && haAuthMode.value === 'oauth') ||
    (!activePreset.value && customAuthType.value === 'oauth');
  if (!supportsOAuth) {
    oauthConnected.value = false;
    oauthStagingId.value = '';
    return;
  }
  const fallback = activePreset.value?.provider_id || providerId.value || 'custom_mcp';
  const slug = stagingSlugFor(displayLabel.value, fallback);
  const saved = sessionStorage.getItem(`alberto_oauth_staging:${slug}`);
  oauthConnected.value = Boolean(saved);
  oauthStagingId.value = saved || '';
}

function onOwnerUserChange(nextId: string) {
  ownerUserId.value = nextId;
  if (!activePreset.value) return;
  const user = householdUsers.value.find((u) => u.id === nextId);
  displayLabel.value = user
    ? `${user.display_name} — ${activePreset.value.default_display_label}`
    : activePreset.value.default_display_label;
  restoreStagedOAuth();
}

const categories = computed(() => {
  const set = new Set<string>();
  for (const p of presets.value) {
    if (p.category) set.add(p.category);
  }
  return ['all', ...Array.from(set)];
});

const categoryOptions = computed(() =>
  categories.value.map((cat) => ({
    value: cat,
    label: cat === 'all' ? 'All Categories' : cat,
  })),
);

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

const drawerTitle = computed(() => {
  if (drawerStep.value === 'browse') return 'Add Integration';
  return activePreset.value
    ? `Configure ${activePreset.value.name}`
    : 'Connect Custom MCP Server';
});

function connectedCountFor(pid: string): number {
  return integrations.value.filter((i) => i.provider_id === pid).length;
}

function resetDynamicFields() {
  for (const key of Object.keys(configValues)) delete configValues[key];
  for (const key of Object.keys(secretValues)) delete secretValues[key];
}

function openAddDrawer() {
  drawerStep.value = 'browse';
  search.value = '';
  activeCategory.value = 'all';
  activePreset.value = null;
  addDrawerOpen.value = true;
}

function selectPreset(preset: ProviderPreset) {
  const defaultOwner = auth.currentUser;
  activePreset.value = preset;
  providerId.value = preset.provider_id;
  if (preset.auth_method === 'oauth2_pkce' && defaultOwner) {
    ownerUserId.value = defaultOwner.id;
    displayLabel.value = `${defaultOwner.display_name} — ${preset.default_display_label}`;
  } else {
    ownerUserId.value = '';
    displayLabel.value = preset.default_display_label;
  }
  haAuthMode.value = 'secret_url';
  mcpUrl.value = preset.provider_id === 'home_assistant' ? '' : (preset.default_url ?? '');
  restoreStagedOAuth();
  resetDynamicFields();
  for (const field of preset.config_fields) configValues[field.key] = '';
  for (const field of preset.secret_fields) secretValues[field.key] = '';
  drawerStep.value = 'configure';
}

function selectCustomMcp() {
  activePreset.value = null;
  providerId.value = 'custom_mcp';
  displayLabel.value = 'Custom MCP';
  mcpUrl.value = 'http://127.0.0.1:8101/mcp';
  resetDynamicFields();
  resetCustomAuth();
  restoreStagedOAuth();
  drawerStep.value = 'configure';
}

function closeAddDrawer() {
  addDrawerOpen.value = false;
  drawerStep.value = 'browse';
}

async function loadAll() {
  loading.value = true;
  try {
    const [cat, ints, usr] = await Promise.all([
      request<{ items: ProviderPreset[] }>('/api/v1/integrations/catalog'),
      request<{ items: IntegrationRow[] }>('/api/v1/integrations'),
      request<{ items: Array<{ id: string; display_name: string; role: string }> }>('/api/v1/users').catch(
        () => ({ items: auth.currentUser ? [auth.currentUser] : [] }),
      ),
    ]);
    presets.value = cat.items ?? [];
    integrations.value = ints.items ?? [];
    householdUsers.value = usr.items ?? [];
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
    if (ownerUserId.value) cleanConfig.OWNER_USER_ID = ownerUserId.value;
    if (oauthStagingId.value) cleanConfig.OAUTH_STAGING_ID = oauthStagingId.value;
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
      const sendUrlOverride =
        preset.provider_id !== 'home_assistant' || haAuthMode.value === 'oauth';
      if (sendUrlOverride) {
        body.url_override = mcpUrl.value.trim() || undefined;
      }
    } else {
      const headers: Record<string, string> = {};
      if (customAuthType.value === 'bearer' && customBearerToken.value.trim()) {
        cleanSecrets.MCP_AUTH_TOKEN = customBearerToken.value.trim();
        headers.Authorization = 'Bearer ${MCP_AUTH_TOKEN}';
      } else if (customAuthType.value === 'api_key' && customApiKeyValue.value.trim()) {
        const hdr = customApiKeyHeader.value.trim() || 'X-API-Key';
        cleanSecrets.MCP_API_KEY = customApiKeyValue.value.trim();
        headers[hdr] = '${MCP_API_KEY}';
      } else if (
        customAuthType.value === 'basic' &&
        (customBasicUser.value.trim() || customBasicPass.value.trim())
      ) {
        cleanSecrets.MCP_BASIC_AUTH = btoa(`${customBasicUser.value}:${customBasicPass.value}`);
        headers.Authorization = 'Basic ${MCP_BASIC_AUTH}';
      } else if (customAuthType.value === 'custom_headers') {
        customHeaders.value.forEach((row, idx) => {
          const name = row.name.trim();
          const val = row.value.trim();
          if (!name || !val) return;
          if (row.secret) {
            const key = `MCP_HEADER_${idx + 1}`;
            cleanSecrets[key] = val;
            headers[name] = `\${${key}}`;
          } else {
            headers[name] = val;
          }
        });
      }

      body.server_cfg = {
        server_id: providerId.value.trim() || 'custom_mcp',
        transport: 'http',
        url: mcpUrl.value.trim(),
        headers,
        env: cleanConfig,
      };
    }

    const res = await request<{ agent_id: string }>('/api/v1/integrations', {
      method: 'POST',
      idempotent: true,
      body: JSON.stringify(body),
    });
    for (const key of Object.keys(secretValues)) secretValues[key] = '';
    resetCustomAuth();
    closeAddDrawer();
    ui.showToast(`Provisioned ${res.agent_id} — ready to activate`, 'success');
    await loadAll();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    busy.value = false;
  }
}

const oauthBusy = ref(false);
const oauthConnected = ref(false);
const oauthStagingId = ref<string>('');
const showOAuthGuide = ref(false);
const showManualOAuth = ref(false);

const OAUTH_CRED_KEYS = new Set([
  'OAUTH_CLIENT_ID',
  'OAUTH_CLIENT_SECRET',
  'OAUTH_ACCESS_TOKEN',
  'OAUTH_REFRESH_TOKEN',
]);

const visibleConfigFields = computed(() =>
  (activePreset.value?.config_fields ?? []).filter(
    (f) => activePreset.value?.auth_method !== 'oauth2_pkce' || !OAUTH_CRED_KEYS.has(f.key),
  ),
);

const visibleSecretFields = computed(() =>
  (activePreset.value?.secret_fields ?? []).filter((f) => {
    if (activePreset.value?.auth_method === 'oauth2_pkce' && OAUTH_CRED_KEYS.has(f.key)) {
      return false;
    }
    if (activePreset.value?.provider_id === 'home_assistant' && haAuthMode.value === 'oauth') {
      return false;
    }
    return true;
  }),
);

const isDynamicMcpOAuth = computed(
  () =>
    (activePreset.value?.provider_id === 'home_assistant' && haAuthMode.value === 'oauth') ||
    (!activePreset.value && customAuthType.value === 'oauth'),
);

const manualOAuthConfigFields = computed(() =>
  (activePreset.value?.config_fields ?? []).filter((f) => OAUTH_CRED_KEYS.has(f.key)),
);

const manualOAuthSecretFields = computed(() =>
  (activePreset.value?.secret_fields ?? []).filter((f) => OAUTH_CRED_KEYS.has(f.key)),
);

async function copyRedirectUri() {
  const uri = 'http://localhost:8000/api/v1/oauth/callback';
  try {
    await navigator.clipboard.writeText(uri);
    ui.showToast('Redirect URI copied to clipboard', 'success');
  } catch {
    ui.showToast(uri, 'info');
  }
}

async function startOAuthConnect() {
  const pid = activePreset.value?.provider_id || providerId.value.trim() || 'custom_mcp';
  const fallbackLabel = activePreset.value?.default_display_label || pid;
  const dynamicOAuth = isDynamicMcpOAuth.value;
  if (dynamicOAuth && !mcpUrl.value.trim()) {
    ui.showToast('Enter the MCP Endpoint URL before starting OAuth', 'danger');
    return;
  }
  oauthBusy.value = true;
  try {
    const instId = stagingSlugFor(displayLabel.value || fallbackLabel, pid);
    const res = await request<{ authorization_url: string; state: string }>('/api/v1/oauth/start', {
      method: 'POST',
      body: JSON.stringify({
        provider_id: pid,
        integration_instance_id: instId,
        mcp_url: dynamicOAuth ? mcpUrl.value.trim() : undefined,
        client_id: configValues.OAUTH_CLIENT_ID || undefined,
        client_secret: secretValues.OAUTH_CLIENT_SECRET || undefined,
      }),
    });
    const popup = window.open(res.authorization_url, 'alberto_oauth', 'width=520,height=640');
    const onMsg = (ev: MessageEvent) => {
      if (ev.data?.type !== 'alberto_oauth_complete') return;
      window.removeEventListener('message', onMsg);
      if (ev.data.ok) {
        const sid = String(ev.data.integration_instance_id || instId);
        oauthConnected.value = true;
        oauthStagingId.value = sid;
        sessionStorage.setItem(`alberto_oauth_staging:${instId}`, sid);
        ui.showToast('OAuth connected — tokens saved in Vault', 'success');
      } else {
        ui.showToast('OAuth did not complete', 'danger');
      }
      popup?.close();
    };
    window.addEventListener('message', onMsg);
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    oauthBusy.value = false;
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

// Edit integration modal
const editTarget = ref<IntegrationRow | null>(null);
const editLabel = ref('');
const editUrl = ref('');
const editHasUrl = ref(false);
const editConfigValues = reactive<Record<string, string>>({});
const editSecrets = reactive<Record<string, string>>({});
const editConfiguredSecrets = ref<string[]>([]);
const editOAuthBusy = ref(false);
const editOAuthJustConnected = ref(false);
const editShowManualOAuth = ref(false);

const editPreset = computed<ProviderPreset | null>(() => {
  if (!editTarget.value) return null;
  const pid = editTarget.value.provider_id === 'openrouteservice' ? 'maps' : editTarget.value.provider_id;
  return presets.value.find((p) => p.provider_id === pid) ?? null;
});

const editIsOAuthPreset = computed(() => editPreset.value?.auth_method === 'oauth2_pkce');

const editHasOAuthTokens = computed(
  () =>
    editOAuthJustConnected.value ||
    editConfiguredSecrets.value.includes('OAUTH_ACCESS_TOKEN') ||
    editConfiguredSecrets.value.includes('OAUTH_REFRESH_TOKEN'),
);

const editVisibleConfigFields = computed(() =>
  (editPreset.value?.config_fields ?? []).filter(
    (f) => !editIsOAuthPreset.value || !OAUTH_CRED_KEYS.has(f.key),
  ),
);

const editVisibleSecretFields = computed(() =>
  (editPreset.value?.secret_fields ?? []).filter(
    (f) => !editIsOAuthPreset.value || !OAUTH_CRED_KEYS.has(f.key),
  ),
);

const editManualOAuthConfigFields = computed(() =>
  (editPreset.value?.config_fields ?? []).filter((f) => OAUTH_CRED_KEYS.has(f.key)),
);

const editManualOAuthSecretFields = computed(() =>
  (editPreset.value?.secret_fields ?? []).filter((f) => OAUTH_CRED_KEYS.has(f.key)),
);

async function startEditOAuthConnect() {
  if (!editTarget.value) return;
  const target = editTarget.value;
  editOAuthBusy.value = true;
  try {
    const res = await request<{ authorization_url: string; state: string }>('/api/v1/oauth/start', {
      method: 'POST',
      body: JSON.stringify({
        provider_id: target.provider_id,
        integration_instance_id: target.id,
        mcp_url: editHasUrl.value ? editUrl.value.trim() || undefined : undefined,
        client_id: editConfigValues.OAUTH_CLIENT_ID?.trim() || undefined,
        client_secret: editSecrets.OAUTH_CLIENT_SECRET?.trim() || undefined,
      }),
    });
    const popup = window.open(res.authorization_url, 'alberto_oauth', 'width=520,height=640');
    const onMsg = async (ev: MessageEvent) => {
      if (ev.data?.type !== 'alberto_oauth_complete') return;
      window.removeEventListener('message', onMsg);
      if (ev.data.ok) {
        editOAuthJustConnected.value = true;
        ui.showToast('Google account connected — tokens saved in Vault', 'success');
        try {
          const detail = await request<{ configured_secret_keys?: string[] }>(
            `/api/v1/integrations/${encodeURIComponent(target.id)}`,
          );
          if (editTarget.value?.id === target.id) {
            editConfiguredSecrets.value = detail.configured_secret_keys ?? [];
          }
        } catch {
          // Badge already reflects editOAuthJustConnected
        }
      } else {
        ui.showToast('OAuth did not complete', 'danger');
      }
      popup?.close();
    };
    window.addEventListener('message', onMsg);
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    editOAuthBusy.value = false;
  }
}

async function openEditIntegration(item: IntegrationRow) {
  editTarget.value = item;
  editLabel.value = item.display_label;
  editUrl.value = '';
  editHasUrl.value = false;
  editConfiguredSecrets.value = [];
  editOAuthBusy.value = false;
  editOAuthJustConnected.value = false;
  editShowManualOAuth.value = false;
  for (const k of Object.keys(editConfigValues)) delete editConfigValues[k];
  for (const k of Object.keys(editSecrets)) delete editSecrets[k];

  const preset =
    presets.value.find(
      (p) => p.provider_id === (item.provider_id === 'openrouteservice' ? 'maps' : item.provider_id),
    ) ?? null;
  if (preset) {
    for (const f of preset.config_fields) editConfigValues[f.key] = '';
    for (const f of preset.secret_fields) editSecrets[f.key] = '';
  }

  try {
    const detail = await request<{
      endpoint_config?: { url?: string; env?: Record<string, string> };
      configured_secret_keys?: string[];
    }>(`/api/v1/integrations/${encodeURIComponent(item.id)}`);
    editConfiguredSecrets.value = detail.configured_secret_keys ?? [];
    const ep = detail.endpoint_config ?? {};
    if (typeof ep.url === 'string' && ep.url.length > 0 && !ep.url.includes('${')) {
      editHasUrl.value = true;
      editUrl.value = ep.url;
    }
    const env = ep.env ?? {};
    for (const k of Object.keys(editConfigValues)) {
      if (typeof env[k] === 'string') editConfigValues[k] = env[k];
    }
  } catch (err) {
    ui.showToast(`Failed to load integration details: ${(err as Error).message}`, 'danger');
  }
}

async function saveEditIntegration() {
  if (!editTarget.value) return;
  busy.value = true;
  try {
    const secretsToSend: Record<string, string> = {};
    for (const [k, v] of Object.entries(editSecrets)) {
      if (v.trim()) secretsToSend[k] = v.trim();
    }
    const configToSend: Record<string, string> = {};
    for (const [k, v] of Object.entries(editConfigValues)) {
      if (v.trim()) configToSend[k] = v.trim();
    }
    const res = await request<{ restarted?: boolean }>(
      `/api/v1/integrations/${encodeURIComponent(editTarget.value.id)}`,
      {
        method: 'PATCH',
        body: JSON.stringify({
          display_label: editLabel.value.trim() || undefined,
          url_override: editHasUrl.value ? editUrl.value.trim() : undefined,
          config_values: Object.keys(configToSend).length > 0 ? configToSend : undefined,
          secrets: Object.keys(secretsToSend).length > 0 ? secretsToSend : undefined,
        }),
      },
    );
    ui.showToast(
      res.restarted ? 'Updated integration and restarted bot' : 'Updated integration',
      'success',
    );
    editTarget.value = null;
    await loadAll();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    busy.value = false;
  }
}

async function refreshIntegrationTools(item: IntegrationRow) {
  refreshingId.value = item.id;
  try {
    const res = await request<IntegrationRefreshResult>(
      `/api/v1/integrations/${encodeURIComponent(item.id)}/refresh`,
      { method: 'POST' },
    );
    driftReport.value = res;
    if (res.drifted) {
      ui.showToast(
        `${item.display_label}: manifest v${res.previous_version} → v${res.new_version}`,
        'info',
      );
      await loadAll();
    } else {
      ui.showToast(`${item.display_label} up to date (${res.total_tools} tools)`, 'success');
    }
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    refreshingId.value = null;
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
          <h1 class="page-header-title">Integrations</h1>
          <BaseBadge tone="neutral">{{ integrations.length }} Configured</BaseBadge>
        </div>
        <p class="page-header-sub">
          Manage your connected services and specialist bots. Add new providers from the catalog anytime.
        </p>
      </div>
      <BaseButton variant="primary" size="sm" data-testid="add-integration-btn" @click="openAddDrawer">
        <Plus :size="14" />
        Add Integration
      </BaseButton>
    </div>

    <!-- Loading Skeleton -->
    <div v-if="loading && integrations.length === 0" class="grid-auto">
      <div class="skeleton" style="height: 132px" />
      <div class="skeleton" style="height: 132px" />
      <div class="skeleton" style="height: 132px" />
    </div>

    <!-- Calm Empty State -->
    <BaseCard v-else-if="integrations.length === 0" padding="lg">
      <div class="empty-state">
        <Store :size="28" style="color: var(--accent-primary)" />
        <p class="empty-state-title">No integrations configured yet</p>
        <p class="muted">
          Connect external services or custom MCP servers — each instance provisions one isolated specialist bot.
        </p>
        <BaseButton variant="primary" size="sm" style="margin-top: 6px" @click="openAddDrawer">
          <Plus :size="14" />
          Add Integration
        </BaseButton>
      </div>
    </BaseCard>

    <!-- Configured Integrations Grid -->
    <div v-else class="grid-auto">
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
          <BaseButton
            variant="secondary"
            size="sm"
            :loading="refreshingId === item.id"
            :disabled="refreshingId !== null && refreshingId !== item.id"
            @click="refreshIntegrationTools(item)"
          >
            <RefreshCw :size="13" />
            Refresh Tools
          </BaseButton>
          <BaseButton variant="secondary" size="sm" @click="openEditIntegration(item)">
            <Pencil :size="13" />
            Edit
          </BaseButton>
          <BaseButton variant="ghost" size="sm" @click="disconnectTarget = item">
            <Trash2 :size="13" />
            Disconnect
          </BaseButton>
        </div>
      </BaseCard>
    </div>

    <!-- Add Integration Slide-Over Drawer (Step 1: Browse Catalog -> Step 2: Configure) -->
    <BaseDrawer :open="addDrawerOpen" :title="drawerTitle" width="540px" @close="closeAddDrawer">
      <!-- Step 1: Browse Available Providers -->
      <div v-if="drawerStep === 'browse'" class="stack">
        <div class="drawer-filter-row">
          <div class="search-box">
            <Search :size="14" class="search-ic" />
            <BaseInput v-model="search" placeholder="Search integrations..." />
          </div>
          <BaseSelect v-model="activeCategory" :options="categoryOptions" />
        </div>

        <!-- Custom MCP Option -->
        <BaseCard interactive padding="sm" class="custom-mcp-card" @click="selectCustomMcp">
          <div class="row-between">
            <div class="row">
              <Server :size="16" style="color: var(--accent-primary)" />
              <div>
                <strong style="font-size: var(--text-sm)">Custom MCP Server</strong>
                <p class="muted" style="font-size: var(--text-xs)">
                  Connect any self-hosted HTTP MCP endpoint
                </p>
              </div>
            </div>
            <BaseButton variant="secondary" size="sm">Configure</BaseButton>
          </div>
        </BaseCard>

        <div v-if="filteredPresets.length === 0" class="empty-state">
          <p class="empty-state-title">No matching providers</p>
          <p class="muted">Try another search term or connect a Custom MCP Server above.</p>
        </div>

        <div v-else class="stack">
          <BaseCard
            v-for="preset in filteredPresets"
            :key="preset.provider_id"
            class="preset-card stack"
            padding="sm"
          >
            <div class="row-between">
              <div class="row">
                <strong>{{ preset.name }}</strong>
                <BaseBadge v-if="connectedCountFor(preset.provider_id) > 0" tone="online">
                  {{ connectedCountFor(preset.provider_id) }} connected
                </BaseBadge>
              </div>
              <BaseBadge :tone="preset.trust_zone === 'untrusted_input' ? 'approval' : 'neutral'">
                {{ preset.category }}
              </BaseBadge>
            </div>
            <p class="muted preset-desc">{{ preset.description }}</p>
            <div class="row-between preset-footer">
              <span class="mono muted" style="font-size: 11px">
                {{ preset.auth_method }}{{ preset.optional ? ' · Optional' : '' }}
              </span>
              <BaseButton variant="secondary" size="sm" @click="selectPreset(preset)">
                <Plug :size="13" />
                {{ connectedCountFor(preset.provider_id) > 0 && preset.multi_instance ? 'Add Instance' : 'Connect' }}
              </BaseButton>
            </div>
          </BaseCard>
        </div>
      </div>

      <!-- Step 2: Configure Selected Provider -->
      <form v-else class="stack" @submit.prevent="connectIntegration">
        <div>
          <BaseButton variant="ghost" size="sm" @click="drawerStep = 'browse'">
            <ArrowLeft :size="14" />
            All Providers
          </BaseButton>
        </div>

        <p v-if="activePreset?.setup_hint" class="setup-hint muted">
          {{ activePreset.setup_hint }}
        </p>

        <div v-if="activePreset?.provider_id === 'open_meteo'" class="oauth-guide-box">
          <div style="font-weight: 600; font-size: var(--text-xs); margin-bottom: 6px">
            How Open-Meteo works (Zero API Key)
          </div>
          <ul class="oauth-guide-steps" style="list-style: disc; margin-top: 0">
            <li>
              <strong>No sign-up or secret needed:</strong> Connects directly to free, open-source
              <a href="https://open-meteo.com/" target="_blank" rel="noopener noreferrer">
                Open-Meteo
              </a>
              APIs via a built-in local MCP server.
            </li>
            <li>
              <strong>Included tools (read-only, no approval prompts):</strong> Current weather,
              1–14 day forecasts, Air Quality (US/EU AQI, PM2.5, PM10, UV), and city lookup.
            </li>
            <li>
              <strong>Optional defaults below:</strong> Set a home city so you can just ask
              <em>"What's the weather?"</em>, or leave both blank and name any city in chat.
            </li>
          </ul>
        </div>

        <div v-if="activePreset?.provider_id === 'maps'" class="oauth-guide-box">
          <div style="font-weight: 600; font-size: var(--text-xs); margin-bottom: 6px">
            Step-by-step Maps Bot setup (Free, no credit card — use either key or both)
          </div>
          <ol class="oauth-guide-steps" style="margin-top: 0">
            <li>
              <strong>Live Traffic (Recommended):</strong> Create a free account at
              <a
                href="https://developer.tomtom.com/"
                target="_blank"
                rel="noopener noreferrer"
              >
                developer.tomtom.com
              </a>
              (2,500 free live traffic routing requests/day, no card) and paste your key into
              <strong>TomTom API Key</strong>.
            </li>
            <li>
              <strong>OpenStreetMap Fallback &amp; Geocoding (Optional):</strong> Create a free
              token at
              <a
                href="https://openrouteservice.org/dev/#/signup"
                target="_blank"
                rel="noopener noreferrer"
              >
                openrouteservice.org
              </a>
              (2,000 free requests/day) and paste it into
              <strong>OpenRouteService API Key</strong>.
            </li>
            <li>
              Click <strong>Connect</strong> — keys are stored encrypted in <code>vault.db</code>.
            </li>
          </ol>
        </div>

        <div v-if="activePreset?.provider_id === 'home_assistant'" class="oauth-guide-box">
          <div style="font-weight: 600; font-size: var(--text-xs); margin-bottom: 6px">
            Step-by-step Home Assistant setup (ha-mcp)
          </div>
          <ol class="oauth-guide-steps" style="margin-top: 0">
            <li>
              Follow the
              <a
                href="https://homeassistant-ai.github.io/ha-mcp/setup/"
                target="_blank"
                rel="noopener noreferrer"
              >
                ha-mcp Setup Wizard
              </a>
              to install the <strong>HA Custom Component</strong> (recommended) or run the HA App /
              Docker / <code>uvx</code> server.
            </li>
            <li v-if="haAuthMode === 'secret_url'">
              In Home Assistant, open
              <strong>Settings → Devices &amp; Services → HA-MCP Server → Configure</strong>, copy
              your secret webhook URL (e.g.
              <code>http://homeassistant.local:8123/api/webhook/...</code> or
              <code>http://&lt;host&gt;:9583/private_...</code>), and paste it into
              <strong>HA-MCP Secret URL</strong> below (stored encrypted in <code>vault.db</code>).
            </li>
            <li v-else>
              Enter your <code>ha-mcp-oauth</code> Streamable HTTP endpoint URL below (e.g.
              <code>https://ha-mcp.example.com/mcp</code>), then click
              <strong>Sign in with OAuth</strong> (uses MCP OAuth 2.1 auto-discovery + Dynamic
              Client Registration).
            </li>
          </ol>
        </div>

        <div v-if="activePreset?.provider_id === 'wealthfam'" class="oauth-guide-box">
          <div style="font-weight: 600; font-size: var(--text-xs); margin-bottom: 6px">
            Step-by-step WealthFam MCP setup (Read-only)
          </div>
          <ol class="oauth-guide-steps" style="margin-top: 0">
            <li>
              Open your
              <a href="https://wealthfam.in/" target="_blank" rel="noopener noreferrer">
                WealthFam
              </a>
              account and generate a personal MCP token (starts with <code>wfam_mcp_</code>).
            </li>
            <li>
              Keep <strong>MCP Endpoint URL</strong> set to
              <code>https://mcp.wealthfam.in/mcp</code> (exposes 15 read-only household finance
              tools with masked account identifiers).
            </li>
            <li>
              Paste your token into <strong>WealthFam MCP Token</strong> below (stored encrypted
              in <code>vault.db</code>) and click <strong>Connect</strong>.
            </li>
          </ol>
        </div>

        <div v-if="activePreset?.provider_id === 'iploom'" class="oauth-guide-box">
          <div style="font-weight: 600; font-size: var(--text-xs); margin-bottom: 6px">
            Step-by-step IPLoom MCP setup (Read-only)
          </div>
          <ol class="oauth-guide-steps" style="margin-top: 0">
            <li>
              In IPLoom, enable MCP in <strong>Settings → API Keys &amp; MCP</strong> and create an
              API key (starts with <code>iplm_</code>).
            </li>
            <li>
              Confirm <strong>MCP Endpoint URL</strong> points to your IPLoom instance with the
              trailing slash, e.g. <code>http://192.168.0.11:8000/mcp/</code> (exposes 19 read-only
              IPAM &amp; network monitoring tools).
            </li>
            <li>
              Paste your API key into <strong>IPLoom API Key</strong> below (stored encrypted in
              <code>vault.db</code>) and click <strong>Connect</strong>.
            </li>
          </ol>
        </div>

        <div v-if="activePreset?.provider_id === 'invento'" class="oauth-guide-box">
          <div style="font-weight: 600; font-size: var(--text-xs); margin-bottom: 6px">
            Step-by-step Invento MCP setup
          </div>
          <ol class="oauth-guide-steps" style="margin-top: 0">
            <li>
              Confirm your Invento server exposes MCP at
              <code>http://192.168.0.7:8000/mcp</code> (36 inventory tools for components, boxes,
              orders, projects, and stock usage).
            </li>
            <li>
              Ensure Invento allows your LAN host header in MCP transport security settings if
              connecting by IP address.
            </li>
            <li>
              Paste your key into <strong>Invento API Key</strong> below (sent as
              <code>X-API-Key</code>, stored encrypted in <code>vault.db</code>) and click
              <strong>Connect</strong>.
            </li>
          </ol>
        </div>

        <div v-if="activePreset?.provider_id === 'github'" class="oauth-guide-box">
          <div style="font-weight: 600; font-size: var(--text-xs); margin-bottom: 6px">
            Step-by-step GitHub MCP setup
          </div>
          <ol class="oauth-guide-steps" style="margin-top: 0">
            <li>
              Open
              <a
                href="https://github.com/settings/personal-access-tokens/new"
                target="_blank"
                rel="noopener noreferrer"
              >
                GitHub → Fine-grained Personal Access Tokens
              </a>
              and create a token scoped only to the repositories you want Alberto to inspect.
            </li>
            <li>
              Grant read permissions for <strong>Contents</strong>, <strong>Issues</strong>, and
              <strong>Pull requests</strong> (write actions always require HITL approval).
            </li>
            <li>
              Paste the token (<code>github_pat_...</code>) below (stored encrypted in
              <code>vault.db</code>) and click <strong>Connect</strong>.
            </li>
          </ol>
        </div>

        <div v-if="activePreset?.provider_id === 'notion'" class="oauth-guide-box">
          <div style="font-weight: 600; font-size: var(--text-xs); margin-bottom: 6px">
            Step-by-step Notion MCP setup
          </div>
          <ol class="oauth-guide-steps" style="margin-top: 0">
            <li>
              Open
              <a
                href="https://www.notion.so/profile/integrations"
                target="_blank"
                rel="noopener noreferrer"
              >
                Notion → My Integrations
              </a>
              and click <strong>+ New integration</strong> (Internal).
            </li>
            <li>
              Copy the <strong>Internal Integration Secret</strong> (<code>ntn_...</code>) and
              share only the specific Notion pages or databases you want this bot to access via
              <strong>••• → Connections</strong>.
            </li>
            <li>
              Paste the secret below (encrypted in <code>vault.db</code>) and click
              <strong>Connect</strong>.
            </li>
          </ol>
        </div>

        <div v-if="activePreset?.provider_id === 'caldav_imap'" class="oauth-guide-box">
          <div style="font-weight: 600; font-size: var(--text-xs); margin-bottom: 6px">
            Step-by-step CalDAV / IMAP setup
          </div>
          <ol class="oauth-guide-steps" style="margin-top: 0">
            <li>
              Generate a dedicated <strong>App Password</strong> from your mail/calendar provider
              (Fastmail, Nextcloud, Radicale, or Dovecot) — never use your main account password.
            </li>
            <li>
              Enter your TLS <strong>CalDAV URL</strong> and/or <strong>IMAP Host</strong>
              (e.g. <code>imap.fastmail.com:993</code>) plus your username below.
            </li>
            <li>
              Paste the app password (encrypted in <code>vault.db</code>) and click
              <strong>Connect</strong>.
            </li>
          </ol>
        </div>

        <BaseSelect
          v-if="householdUsers.length > 0"
          :model-value="ownerUserId"
          label="Belongs to"
          :options="ownerUserOptions"
          hint="Assign this integration to a specific household member or keep it shared."
          @update:model-value="onOwnerUserChange"
        />

        <BaseInput
          v-if="!activePreset"
          v-model="providerId"
          label="Provider ID"
          placeholder="custom_mcp"
          monospace
        />
        <BaseInput v-model="displayLabel" label="Display Label" placeholder="e.g. Work Gmail" />
        <BaseSelect
          v-if="activePreset?.provider_id === 'home_assistant'"
          :model-value="haAuthMode"
          label="Connection Mode"
          :options="haAuthModeOptions"
          @update:model-value="
            (val: string) => {
              haAuthMode = val as 'secret_url' | 'oauth';
              restoreStagedOAuth();
            }
          "
        />

        <BaseInput
          v-if="
            (!activePreset || activePreset.default_transport === 'http') &&
            !(activePreset?.provider_id === 'home_assistant' && haAuthMode === 'secret_url')
          "
          v-model="mcpUrl"
          label="MCP Endpoint URL"
          :placeholder="
            activePreset?.provider_id === 'home_assistant'
              ? 'https://ha-mcp.example.com/mcp'
              : 'http://127.0.0.1:8101/mcp'
          "
          monospace
        />

        <!-- Custom MCP Authorization Section -->
        <div v-if="!activePreset" class="auth-section stack">
          <BaseSelect
            :model-value="customAuthType"
            label="Authorization"
            :options="customAuthOptions"
            hint="Credentials are stored encrypted in Vault and injected via ${SECRET} placeholders."
            @update:model-value="
              (val: string) => {
                customAuthType = val as CustomAuthType;
                restoreStagedOAuth();
              }
            "
          />

          <BaseInput
            v-if="customAuthType === 'bearer'"
            v-model="customBearerToken"
            label="Bearer Token"
            type="password"
            placeholder="eyJhbGciOi..."
            monospace
          />

          <div v-else-if="customAuthType === 'api_key'" class="stack">
            <BaseInput
              v-model="customApiKeyHeader"
              label="Header Name"
              placeholder="X-API-Key or X-App-Key"
              monospace
            />
            <BaseInput
              v-model="customApiKeyValue"
              label="API Key / App Key"
              type="password"
              placeholder="sk-..."
              monospace
            />
          </div>

          <div v-else-if="customAuthType === 'basic'" class="grid-2">
            <BaseInput
              v-model="customBasicUser"
              label="Username"
              placeholder="admin"
              autocomplete="off"
            />
            <BaseInput
              v-model="customBasicPass"
              label="Password"
              type="password"
              placeholder="••••••••"
              autocomplete="new-password"
            />
          </div>

          <div v-else-if="customAuthType === 'custom_headers'" class="stack">
            <div v-for="(hdr, idx) in customHeaders" :key="idx" class="custom-hdr-row">
              <BaseInput v-model="hdr.name" placeholder="Header (e.g. X-App-Key)" monospace />
              <BaseInput
                v-model="hdr.value"
                :type="hdr.secret ? 'password' : 'text'"
                placeholder="Value"
                monospace
              />
              <label class="hdr-secret-toggle" title="Store value encrypted in Vault">
                <input v-model="hdr.secret" type="checkbox" />
                <span>Secret</span>
              </label>
              <BaseButton
                variant="ghost"
                size="sm"
                aria-label="Remove header"
                @click="removeCustomHeaderRow(idx)"
              >
                <Trash2 :size="13" />
              </BaseButton>
            </div>
            <div>
              <BaseButton variant="secondary" size="sm" @click="addCustomHeaderRow">
                <Plus :size="13" />
                Add Header
              </BaseButton>
            </div>
          </div>
        </div>

        <BaseInput
          v-for="field in visibleConfigFields"
          :key="field.key"
          v-model="configValues[field.key]"
          :label="field.label"
          :placeholder="field.placeholder"
          :hint="field.help_text"
        />

        <div
          v-if="activePreset?.auth_method === 'oauth2_pkce'"
          class="oauth-guide-box"
        >
          <button
            type="button"
            class="oauth-guide-toggle row-between"
            @click="showOAuthGuide = !showOAuthGuide"
          >
            <span>Need Google OAuth credentials? Step-by-step setup guide</span>
            <span class="muted">{{ showOAuthGuide ? '▲' : '▼' }}</span>
          </button>
          <ol v-if="showOAuthGuide" class="oauth-guide-steps">
            <li>
              Open
              <a href="https://console.cloud.google.com/" target="_blank" rel="noopener noreferrer">
                Google Cloud Console
              </a>
              and create (or select) a free project.
            </li>
            <li>
              Go to <strong>APIs &amp; Services → Library</strong> and enable
              <strong>{{ activePreset.name }} API</strong> (you can also enable Gmail, Drive, or other
              Google APIs in this same project).
            </li>
            <li>
              Go to <strong>Google Auth Platform → Audience</strong>, choose <strong>External</strong>,
              add your family Gmail addresses under <strong>Test users</strong>, and optionally click
              <strong>Publish App</strong> (unverified is fine for personal use and prevents 7-day token expiry).
            </li>
            <li>
              Go to <strong>Clients → + Create Client → Web application</strong> and add this exact
              <strong>Authorized redirect URI</strong>:
              <div class="redirect-copy-row">
                <code class="mono">http://localhost:8000/api/v1/oauth/callback</code>
                <BaseButton type="button" variant="ghost" size="sm" @click="copyRedirectUri">
                  Copy
                </BaseButton>
              </div>
            </li>
            <li>
              Copy the <strong>Client ID</strong> and <strong>Client Secret</strong> once into
              <code class="mono">.env</code> (shared by all household Google integrations) or paste below,
              then click <strong>Sign in with Google</strong>.
            </li>
          </ol>
        </div>

        <div
          v-if="activePreset?.auth_method === 'oauth2_pkce'"
          class="oauth-callout row-between"
          style="padding: 10px 12px; border-radius: var(--radius-sm); border: 1px solid var(--border-subtle); background: var(--bg-elevated);"
        >
          <div>
            <div style="font-weight: 600; font-size: var(--text-sm);">OAuth 2.1 PKCE</div>
            <div class="muted" style="font-size: var(--text-xs);">
              {{ oauthConnected ? 'Tokens saved securely in Vault.' : 'Enter Client ID/Secret or set in .env, then authorize.' }}
            </div>
          </div>
          <BaseBadge v-if="oauthConnected" tone="online">Connected</BaseBadge>
          <BaseButton v-else variant="secondary" size="sm" :loading="oauthBusy" @click="startOAuthConnect">
            Sign in with Google
          </BaseButton>
        </div>

        <div
          v-if="isDynamicMcpOAuth"
          class="oauth-callout row-between"
          style="padding: 10px 12px; border-radius: var(--radius-sm); border: 1px solid var(--border-subtle); background: var(--bg-elevated);"
        >
          <div>
            <div style="font-weight: 600; font-size: var(--text-sm);">MCP OAuth 2.1 PKCE</div>
            <div class="muted" style="font-size: var(--text-xs);">
              {{
                oauthConnected
                  ? 'Tokens saved securely in Vault.'
                  : 'Auto-discovers server OAuth metadata & registers client dynamically.'
              }}
            </div>
          </div>
          <BaseBadge v-if="oauthConnected" tone="online">Connected</BaseBadge>
          <BaseButton v-else variant="secondary" size="sm" :loading="oauthBusy" @click="startOAuthConnect">
            Sign in with OAuth
          </BaseButton>
        </div>

        <BaseInput
          v-for="field in visibleSecretFields"
          :key="field.key"
          v-model="secretValues[field.key]"
          :label="field.label"
          :placeholder="field.placeholder"
          :hint="field.help_text"
          type="password"
        />

        <div
          v-if="activePreset?.auth_method === 'oauth2_pkce' && (manualOAuthConfigFields.length || manualOAuthSecretFields.length)"
          class="oauth-guide-box"
        >
          <button
            type="button"
            class="oauth-guide-toggle row-between"
            @click="showManualOAuth = !showManualOAuth"
          >
            <span>Advanced: Override Client ID / Secret or paste tokens manually</span>
            <span class="muted">{{ showManualOAuth ? '▲' : '▼' }}</span>
          </button>
          <div v-if="showManualOAuth" class="stack" style="padding: 10px 12px; border-top: 1px solid var(--border-subtle);">
            <BaseInput
              v-for="field in manualOAuthConfigFields"
              :key="field.key"
              v-model="configValues[field.key]"
              :label="field.label"
              :placeholder="field.placeholder"
              :hint="field.help_text"
            />
            <BaseInput
              v-for="field in manualOAuthSecretFields"
              :key="field.key"
              v-model="secretValues[field.key]"
              :label="field.label"
              :placeholder="field.placeholder"
              :hint="field.help_text"
              type="password"
            />
          </div>
        </div>

        <div class="row" style="justify-content: flex-end; margin-top: 8px">
          <BaseButton variant="ghost" size="sm" @click="closeAddDrawer">Cancel</BaseButton>
          <BaseButton variant="primary" size="sm" type="submit" :loading="busy">
            Provision Specialist
          </BaseButton>
        </div>
      </form>
    </BaseDrawer>

    <!-- Edit Connected Integration Modal -->
    <BaseModal
      :open="Boolean(editTarget)"
      :title="`Edit ${editTarget?.display_label ?? 'Integration'}`"
      @close="editTarget = null"
    >
      <form class="stack" @submit.prevent="saveEditIntegration">
        <BaseInput v-model="editLabel" label="Display Label" placeholder="e.g. Maps Bot" required />
        <BaseInput
          v-if="editHasUrl"
          v-model="editUrl"
          label="MCP Server URL"
          placeholder="https://..."
        />
        <div v-if="editVisibleConfigFields.length > 0" class="stack">
          <BaseInput
            v-for="field in editVisibleConfigFields"
            :key="field.key"
            v-model="editConfigValues[field.key]"
            :label="field.label"
            :placeholder="field.placeholder"
            :hint="field.help_text"
          />
        </div>
        <div
          v-if="editIsOAuthPreset"
          class="oauth-callout row-between"
          style="padding: 10px 12px; border-radius: var(--radius-sm); border: 1px solid var(--border-subtle); background: var(--bg-elevated);"
        >
          <div>
            <div class="row" style="gap: 8px">
              <span style="font-weight: 600; font-size: var(--text-sm);">OAuth 2.1 PKCE</span>
              <BaseBadge v-if="editHasOAuthTokens" tone="online">Connected</BaseBadge>
            </div>
            <div class="muted" style="font-size: var(--text-xs);">
              {{
                editHasOAuthTokens
                  ? 'Tokens saved in Vault. Re-authorize anytime to refresh access or switch account.'
                  : 'Sign in with Google to save tokens securely in Vault.'
              }}
            </div>
          </div>
          <BaseButton
            type="button"
            variant="secondary"
            size="sm"
            :loading="editOAuthBusy"
            data-testid="edit-oauth-btn"
            @click="startEditOAuthConnect"
          >
            {{ editHasOAuthTokens ? 'Reconnect with Google' : 'Sign in with Google' }}
          </BaseButton>
        </div>
        <div v-if="editVisibleSecretFields.length > 0" class="stack">
          <div v-for="field in editVisibleSecretFields" :key="field.key" class="stack" style="gap: 4px">
            <div class="row-between">
              <span style="font-size: var(--text-xs); font-weight: 500">{{ field.label }}</span>
              <BaseBadge v-if="editConfiguredSecrets.includes(field.key)" tone="online">
                Saved in Vault
              </BaseBadge>
            </div>
            <BaseInput
              v-model="editSecrets[field.key]"
              :placeholder="
                editConfiguredSecrets.includes(field.key)
                  ? 'Leave blank to keep existing secret'
                  : field.placeholder
              "
              :hint="field.help_text"
              type="password"
            />
          </div>
        </div>
        <div
          v-if="editIsOAuthPreset && (editManualOAuthConfigFields.length || editManualOAuthSecretFields.length)"
          class="oauth-guide-box"
        >
          <button
            type="button"
            class="oauth-guide-toggle row-between"
            @click="editShowManualOAuth = !editShowManualOAuth"
          >
            <span>Advanced: Override Client ID / Secret or paste tokens manually</span>
            <span class="muted">{{ editShowManualOAuth ? '▲' : '▼' }}</span>
          </button>
          <div v-if="editShowManualOAuth" class="stack" style="padding: 10px 12px; border-top: 1px solid var(--border-subtle);">
            <BaseInput
              v-for="field in editManualOAuthConfigFields"
              :key="field.key"
              v-model="editConfigValues[field.key]"
              :label="field.label"
              :placeholder="field.placeholder"
              :hint="field.help_text"
            />
            <div v-for="field in editManualOAuthSecretFields" :key="field.key" class="stack" style="gap: 4px">
              <div class="row-between">
                <span style="font-size: var(--text-xs); font-weight: 500">{{ field.label }}</span>
                <BaseBadge v-if="editConfiguredSecrets.includes(field.key)" tone="online">
                  Saved in Vault
                </BaseBadge>
              </div>
              <BaseInput
                v-model="editSecrets[field.key]"
                :placeholder="
                  editConfiguredSecrets.includes(field.key)
                    ? 'Leave blank to keep existing secret'
                    : field.placeholder
                "
                :hint="field.help_text"
                type="password"
              />
            </div>
          </div>
        </div>
        <div class="row" style="justify-content: flex-end; margin-top: 8px">
          <BaseButton variant="ghost" size="sm" @click="editTarget = null">Cancel</BaseButton>
          <BaseButton variant="primary" size="sm" type="submit" :loading="busy">
            Save Changes
          </BaseButton>
        </div>
      </form>
    </BaseModal>

    <!-- Drift Report Modal -->
    <BaseModal
      :open="Boolean(driftReport)"
      :title="`Tool Refresh — ${driftReport?.display_label ?? 'Integration'}`"
      @close="driftReport = null"
    >
      <div v-if="driftReport" class="stack drift-report">
        <div class="row-between drift-summary">
          <div class="row">
            <BaseBadge :tone="driftReport.drifted ? 'approval' : 'online'">
              {{ driftReport.drifted ? 'Drift detected' : 'Up to date' }}
            </BaseBadge>
            <span class="mono muted" style="font-size: var(--text-xs)">
              <template v-if="driftReport.drifted">
                v{{ driftReport.previous_version }} → v{{ driftReport.new_version }}
              </template>
              <template v-else>v{{ driftReport.new_version }}</template>
              · {{ driftReport.total_tools }} tools
            </span>
          </div>
          <BaseBadge v-if="driftReport.restarted" tone="neutral">Worker restarted</BaseBadge>
        </div>

        <p v-if="!driftReport.drifted" class="muted" style="font-size: var(--text-sm)">
          Live MCP tool manifest matches the active stored version. No changes required.
        </p>

        <template v-else>
          <div
            v-if="driftReport.invalidated_approvals > 0 || driftReport.proposed_prompt_version"
            class="row muted drift-meta"
          >
            <span v-if="driftReport.invalidated_approvals > 0">
              Invalidated HITL approvals: <strong>{{ driftReport.invalidated_approvals }}</strong>
            </span>
            <span v-if="driftReport.proposed_prompt_version">
              Proposed prompt: <span class="mono">v{{ driftReport.proposed_prompt_version }}</span>
            </span>
          </div>

          <div v-if="driftReport.changed_details.length > 0" class="drift-section stack">
            <div class="drift-section-title">
              Changed ({{ driftReport.changed_details.length }})
            </div>
            <div
              v-for="ch in driftReport.changed_details"
              :key="ch.tool_name"
              class="drift-item row-between"
            >
              <div class="drift-item-main">
                <span class="mono">{{ ch.tool_name }}</span>
                <span class="muted drift-reasons">{{ ch.changes.join(', ') }}</span>
              </div>
              <div class="row drift-tags">
                <BaseBadge v-if="ch.prev_class !== ch.new_class" tone="neutral">
                  {{ ch.prev_class }} → {{ ch.new_class }}
                </BaseBadge>
                <BaseBadge
                  v-if="
                    ch.prev_requires_approval !== null &&
                    ch.prev_requires_approval !== ch.new_requires_approval
                  "
                  :tone="ch.new_requires_approval ? 'approval' : 'online'"
                >
                  HITL: {{ ch.prev_requires_approval ? 'on' : 'off' }} →
                  {{ ch.new_requires_approval ? 'on' : 'off' }}
                </BaseBadge>
              </div>
            </div>
          </div>

          <div v-if="driftReport.added_details.length > 0" class="drift-section stack">
            <div class="drift-section-title">Added ({{ driftReport.added_details.length }})</div>
            <div
              v-for="ad in driftReport.added_details"
              :key="ad.tool_name"
              class="drift-item row-between"
            >
              <span class="mono">{{ ad.tool_name }}</span>
              <div class="row drift-tags">
                <BaseBadge tone="neutral">{{ ad.permission_class }}</BaseBadge>
                <BaseBadge v-if="ad.quarantined" tone="approval">Quarantined</BaseBadge>
              </div>
            </div>
          </div>

          <div v-if="driftReport.removed_tools.length > 0" class="drift-section stack">
            <div class="drift-section-title">Removed ({{ driftReport.removed_tools.length }})</div>
            <div v-for="rt in driftReport.removed_tools" :key="rt" class="drift-item">
              <span class="mono muted">{{ rt }}</span>
            </div>
          </div>
        </template>

        <div class="row" style="justify-content: flex-end; margin-top: 4px">
          <BaseButton variant="primary" size="sm" @click="driftReport = null">Done</BaseButton>
        </div>
      </div>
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
.drift-report {
  gap: var(--space-3);
}
.drift-meta {
  gap: var(--space-4);
  font-size: var(--text-xs);
}
.drift-section {
  gap: var(--space-1);
}
.drift-section-title {
  font-size: var(--text-xs);
  font-weight: 600;
  color: var(--text-muted);
  text-transform: uppercase;
  letter-spacing: 0.04em;
}
.drift-item {
  padding: 6px 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface-2, transparent);
  font-size: var(--text-xs);
  gap: var(--space-2);
}
.drift-item-main {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.drift-reasons {
  font-size: 11px;
}
.drift-tags {
  gap: var(--space-1);
  flex-shrink: 0;
}
.drawer-filter-row {
  display: grid;
  grid-template-columns: 1fr 160px;
  gap: var(--space-2);
  align-items: center;
}
.search-box {
  position: relative;
  width: 100%;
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
.preset-card,
.connected-card {
  justify-content: space-between;
}
.preset-desc {
  flex: 1;
  font-size: var(--text-xs);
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
.auth-section {
  padding-top: var(--space-2);
  border-top: 1px solid var(--border-subtle);
}
.custom-hdr-row {
  display: grid;
  grid-template-columns: 1fr 1fr auto auto;
  gap: var(--space-2);
  align-items: center;
}
.hdr-secret-toggle {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: var(--text-xs);
  color: var(--text-secondary);
  cursor: pointer;
  white-space: nowrap;
}
.oauth-guide-box {
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
  overflow: hidden;
}

.oauth-guide-toggle {
  width: 100%;
  padding: 8px 12px;
  border: none;
  background: transparent;
  color: var(--text-primary);
  font-size: var(--text-xs);
  font-weight: 600;
  cursor: pointer;
  text-align: left;
}

.oauth-guide-toggle:hover {
  background: var(--bg-hover);
}

.oauth-guide-steps {
  margin: 0;
  padding: 6px 14px 12px 26px;
  border-top: 1px solid var(--border-subtle);
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: var(--text-xs);
  color: var(--text-secondary);
  line-height: 1.5;
}

.oauth-guide-steps strong {
  color: var(--text-primary);
}

.redirect-copy-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 4px;
  padding: 4px 8px;
  border-radius: var(--radius-sm);
  background: var(--bg-input);
  border: 1px solid var(--border-subtle);
  font-size: 11px;
  color: var(--text-primary);
}
</style>
