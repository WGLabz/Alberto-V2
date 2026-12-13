<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { Play, Plus, Save, Search, Trash2, Wrench } from 'lucide-vue-next';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import BaseCard from '@/components/base/BaseCard.vue';
import BaseInput from '@/components/base/BaseInput.vue';
import BaseModal from '@/components/base/BaseModal.vue';
import { useApi } from '@/composables/useApi';
import { useUiStore } from '@/stores/ui';

interface HelperItem {
  id: string;
  name: string;
  summary: string;
  builtin: boolean;
  lifecycle_status: string;
  code_source: string;
  input_schema: Record<string, unknown>;
  updated_at: string;
}

interface HelperRunResult {
  ok: boolean;
  helper_id: string;
  output: unknown;
  duration_ms: number;
  error?: string | null;
  timed_out?: boolean;
}

const DEFAULT_NEW_CODE = `function run(input) {
  return { echo: input };
}
`;

const DEFAULT_NEW_SCHEMA = JSON.stringify(
  {
    type: 'object',
    properties: {
      value: { type: 'string', description: 'Sample input value' },
    },
  },
  null,
  2,
);

const { request } = useApi();
const ui = useUiStore();

const helpers = ref<HelperItem[]>([]);
const denoAvailable = ref(true);
const loading = ref(true);
const saving = ref(false);
const running = ref(false);

const search = ref('');
const filterKind = ref<'all' | 'builtin' | 'custom'>('all');
const selectedId = ref<string | null>(null);
const activeTab = ref<'source' | 'schema' | 'sandbox'>('source');

// New helper modal
const createOpen = ref(false);
const newId = ref('');
const newName = ref('');
const newSummary = ref('');

// Delete confirmation modal
const deleteOpen = ref(false);

// Editor form state
const formName = ref('');
const formSummary = ref('');
const formCode = ref(DEFAULT_NEW_CODE);
const formSchemaJson = ref(DEFAULT_NEW_SCHEMA);

// Sandbox test runner state
const testInputJson = ref('{"value": "hello"}');
const lastResult = ref<HelperRunResult | null>(null);

const selectedHelper = computed(
  () => helpers.value.find((h) => h.id === selectedId.value) ?? null,
);

const filteredHelpers = computed(() => {
  const q = search.value.trim().toLowerCase();
  return helpers.value.filter((h) => {
    if (filterKind.value === 'builtin' && !h.builtin) return false;
    if (filterKind.value === 'custom' && h.builtin) return false;
    if (!q) return true;
    return (
      h.name.toLowerCase().includes(q) ||
      h.id.toLowerCase().includes(q) ||
      h.summary.toLowerCase().includes(q)
    );
  });
});

function selectHelper(item: HelperItem) {
  selectedId.value = item.id;
  formName.value = item.name;
  formSummary.value = item.summary;
  formCode.value = item.code_source;
  formSchemaJson.value = JSON.stringify(item.input_schema ?? {}, null, 2);
  lastResult.value = null;
}

async function loadHelpers() {
  loading.value = true;
  try {
    const res = await request<{ items: HelperItem[]; deno_available: boolean }>('/api/v1/helpers');
    helpers.value = res.items ?? [];
    denoAvailable.value = res.deno_available;
    if (res.items.length > 0) {
      const target = res.items.find((h) => h.id === selectedId.value) ?? res.items[0];
      selectHelper(target);
    }
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    loading.value = false;
  }
}

async function createHelper() {
  if (!newId.value.trim() || !newName.value.trim()) {
    ui.showToast('Helper ID and name are required', 'danger');
    return;
  }
  saving.value = true;
  try {
    const created = await request<HelperItem>('/api/v1/helpers', {
      method: 'POST',
      body: JSON.stringify({
        id: newId.value.trim(),
        name: newName.value.trim(),
        summary: newSummary.value.trim() || 'Custom deterministic helper',
        code_source: DEFAULT_NEW_CODE,
        input_schema: JSON.parse(DEFAULT_NEW_SCHEMA),
      }),
    });
    createOpen.value = false;
    newId.value = '';
    newName.value = '';
    newSummary.value = '';
    selectedId.value = created.id;
    ui.showToast(`Created helper ${created.id}`, 'success');
    await loadHelpers();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    saving.value = false;
  }
}

async function saveHelper() {
  if (!selectedId.value) return;
  let parsedSchema: Record<string, unknown>;
  try {
    parsedSchema = JSON.parse(formSchemaJson.value || '{}') as Record<string, unknown>;
  } catch {
    ui.showToast('Input schema must be valid JSON', 'danger');
    return;
  }
  saving.value = true;
  try {
    await request<HelperItem>(`/api/v1/helpers/${encodeURIComponent(selectedId.value)}`, {
      method: 'PUT',
      body: JSON.stringify({
        name: formName.value.trim(),
        summary: formSummary.value.trim(),
        code_source: formCode.value,
        input_schema: parsedSchema,
      }),
    });
    ui.showToast(`Saved ${selectedId.value}`, 'success');
    await loadHelpers();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    saving.value = false;
  }
}

async function confirmDelete() {
  if (!selectedHelper.value || selectedHelper.value.builtin) return;
  saving.value = true;
  try {
    const id = selectedHelper.value.id;
    await request(`/api/v1/helpers/${encodeURIComponent(id)}`, { method: 'DELETE' });
    deleteOpen.value = false;
    selectedId.value = null;
    ui.showToast(`Deleted helper ${id}`, 'info');
    await loadHelpers();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    saving.value = false;
  }
}

async function runInSandbox() {
  if (!selectedId.value) return;
  let parsedInput: Record<string, unknown>;
  try {
    parsedInput = JSON.parse(testInputJson.value || '{}') as Record<string, unknown>;
  } catch {
    ui.showToast('Test input must be valid JSON', 'danger');
    return;
  }
  running.value = true;
  try {
    lastResult.value = await request<HelperRunResult>(
      `/api/v1/helpers/${encodeURIComponent(selectedId.value)}/run`,
      {
        method: 'POST',
        body: JSON.stringify({ input: parsedInput }),
      },
    );
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    running.value = false;
  }
}

interface McpToolItem {
  agent_id: string;
  agent_name: string;
  integration_label: string;
  provider_id: string;
  tool_id: number;
  tool_name: string;
  description: string;
  permission_class: string;
  enabled: boolean;
  requires_approval: boolean;
  quarantined: boolean;
}

const shedSection = ref<'helpers' | 'mcp'>('helpers');
const mcpTools = ref<McpToolItem[]>([]);
const mcpSearch = ref('');
const mcpIntegrationFilter = ref('all');

const mcpIntegrations = computed(() => {
  const seen = new Set<string>();
  for (const t of mcpTools.value) seen.add(t.integration_label);
  return ['all', ...Array.from(seen).sort()];
});

const filteredMcpTools = computed(() => {
  const q = mcpSearch.value.trim().toLowerCase();
  return mcpTools.value.filter((t) => {
    if (mcpIntegrationFilter.value !== 'all' && t.integration_label !== mcpIntegrationFilter.value) {
      return false;
    }
    if (!q) return true;
    return (
      t.tool_name.toLowerCase().includes(q) ||
      t.integration_label.toLowerCase().includes(q) ||
      t.description.toLowerCase().includes(q)
    );
  });
});

function permTone(cls: string): 'online' | 'approval' | 'danger' | 'neutral' {
  if (cls === 'destructive') return 'danger';
  if (cls === 'write') return 'approval';
  if (cls === 'read') return 'online';
  return 'neutral';
}

async function loadMcpTools() {
  try {
    const res = await request<{ items: McpToolItem[] }>('/api/v1/tools/mcp');
    mcpTools.value = res.items ?? [];
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function toggleMcpTool(
  tool: McpToolItem,
  field: 'enabled' | 'requires_approval',
  value: boolean,
) {
  try {
    const updated = await request<{ enabled: boolean; requires_approval: boolean }>(
      `/api/v1/tools/mcp/${encodeURIComponent(tool.agent_id)}/${encodeURIComponent(tool.tool_name)}`,
      {
        method: 'PATCH',
        body: JSON.stringify({ [field]: value }),
      },
    );
    tool.enabled = updated.enabled;
    tool.requires_approval = updated.requires_approval;
    ui.showToast(`Updated ${tool.tool_name}`, 'success');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

onMounted(() => {
  void loadHelpers();
  void loadMcpTools();
});
</script>

<template>
  <div class="helpers-page stack">
    <div class="page-header">
      <div>
        <div class="row">
          <h1 class="page-header-title">Tool Shed</h1>
          <BaseBadge :tone="denoAvailable ? 'online' : 'danger'">
            {{ denoAvailable ? 'Deno · 0 perms · 2s' : 'Deno Unavailable' }}
          </BaseBadge>
        </div>
        <p class="page-header-sub">
          Deterministic JavaScript helpers executed in a zero-permission Deno sandbox.
        </p>
      </div>
      <div class="row">
        <div class="segmented" role="tablist">
          <button
            type="button"
            class="segmented-btn"
            :class="{ active: shedSection === 'helpers' }"
            @click="shedSection = 'helpers'"
          >
            JS Helpers ({{ helpers.length }})
          </button>
          <button
            type="button"
            class="segmented-btn"
            :class="{ active: shedSection === 'mcp' }"
            @click="shedSection = 'mcp'"
          >
            MCP Tools ({{ mcpTools.length }})
          </button>
        </div>
        <BaseButton v-if="shedSection === 'helpers'" variant="primary" size="sm" @click="createOpen = true">
          <Plus :size="14" />
          New Helper
        </BaseButton>
      </div>
    </div>

    <!-- MCP / Integration Tools Registry -->
    <div v-if="shedSection === 'mcp'" class="stack">
      <div class="row-between mcp-toolbar">
        <div class="row mcp-filters">
          <BaseInput v-model="mcpSearch" placeholder="Search MCP tools..." class="mcp-search" />
          <select v-model="mcpIntegrationFilter">
            <option v-for="lbl in mcpIntegrations" :key="lbl" :value="lbl">
              {{ lbl === 'all' ? 'All Integrations' : lbl }}
            </option>
          </select>
        </div>
        <span class="muted mono text-xs">
          Showing {{ filteredMcpTools.length }} of {{ mcpTools.length }} discovered tools
        </span>
      </div>

      <BaseCard v-if="filteredMcpTools.length === 0" padding="md">
        <div class="empty-state">
          <Wrench :size="24" class="muted" />
          <p class="empty-state-title">No MCP tools discovered yet</p>
          <p class="muted">Connect an integration in Marketplace to populate its MCP tools here.</p>
        </div>
      </BaseCard>

      <BaseCard v-else padding="sm">
        <div class="mcp-tool-list">
          <div v-for="t in filteredMcpTools" :key="`${t.agent_id}:${t.tool_name}`" class="mcp-tool-row">
            <div class="mcp-tool-info">
              <div class="row-wrap">
                <code class="mono mcp-tool-name">{{ t.tool_name }}</code>
                <BaseBadge :tone="permTone(t.permission_class)">{{ t.permission_class }}</BaseBadge>
                <BaseBadge tone="neutral">{{ t.integration_label }}</BaseBadge>
                <BaseBadge v-if="t.quarantined" tone="danger">Quarantined</BaseBadge>
              </div>
              <p v-if="t.description" class="muted mcp-tool-desc">
                {{ t.description.split('\n')[0] }}
              </p>
            </div>
            <div class="row mcp-toggles">
              <label class="row mcp-toggle-lbl">
                <input
                  type="checkbox"
                  :checked="t.enabled"
                  @change="toggleMcpTool(t, 'enabled', ($event.target as HTMLInputElement).checked)"
                />
                <span>Enabled</span>
              </label>
              <label class="row mcp-toggle-lbl">
                <input
                  type="checkbox"
                  :checked="t.requires_approval"
                  @change="toggleMcpTool(t, 'requires_approval', ($event.target as HTMLInputElement).checked)"
                />
                <span>HITL</span>
              </label>
            </div>
          </div>
        </div>
      </BaseCard>
    </div>

    <div v-else class="studio-grid">
      <!-- Left Rail -->
      <aside class="helper-rail stack">
        <div class="search-box">
          <Search :size="14" class="search-ic" />
          <BaseInput v-model="search" placeholder="Search helpers..." />
        </div>

        <div class="chip-row">
          <button
            v-for="k in [
              { id: 'all', label: 'All' },
              { id: 'builtin', label: 'Built-in' },
              { id: 'custom', label: 'Custom' },
            ]"
            :key="k.id"
            type="button"
            class="filter-chip"
            :class="{ active: filterKind === k.id }"
            @click="filterKind = k.id as typeof filterKind"
          >
            {{ k.label }}
          </button>
        </div>

        <div v-if="loading && helpers.length === 0" class="stack">
          <div class="skeleton" style="height: 54px" />
          <div class="skeleton" style="height: 54px" />
        </div>

        <div v-else-if="filteredHelpers.length === 0" class="empty-state">
          <Wrench :size="20" />
          <p class="muted">No helpers match your filter.</p>
        </div>

        <div v-else class="helper-list stack">
          <button
            v-for="item in filteredHelpers"
            :key="item.id"
            type="button"
            class="helper-item"
            :class="{ active: selectedId === item.id }"
            @click="selectHelper(item)"
          >
            <div class="row-between">
              <strong class="helper-name">{{ item.name }}</strong>
              <BaseBadge :tone="item.builtin ? 'neutral' : 'working'">
                {{ item.builtin ? 'OOB' : 'Custom' }}
              </BaseBadge>
            </div>
            <span class="helper-summary muted">{{ item.summary }}</span>
          </button>
        </div>
      </aside>

      <!-- Right Workbench -->
      <BaseCard v-if="selectedHelper" padding="md" class="workbench stack">
        <div class="row-between workbench-header">
          <div>
            <div class="row">
              <strong>{{ selectedHelper.name }}</strong>
              <span class="mono muted" style="font-size: 12px">{{ selectedHelper.id }}</span>
            </div>
            <p class="muted" style="font-size: 13px">{{ selectedHelper.summary }}</p>
          </div>
          <div class="row">
            <BaseButton
              v-if="!selectedHelper.builtin"
              variant="ghost"
              size="sm"
              @click="deleteOpen = true"
            >
              <Trash2 :size="14" />
              Delete
            </BaseButton>
            <BaseButton variant="primary" size="sm" :loading="saving" @click="saveHelper">
              <Save :size="14" />
              Save
            </BaseButton>
          </div>
        </div>

        <div class="row-between">
          <div class="segmented">
            <button
              type="button"
              class="segmented-btn"
              :class="{ active: activeTab === 'source' }"
              @click="activeTab = 'source'"
            >
              Source (JS)
            </button>
            <button
              type="button"
              class="segmented-btn"
              :class="{ active: activeTab === 'schema' }"
              @click="activeTab = 'schema'"
            >
              Input Schema
            </button>
            <button
              type="button"
              class="segmented-btn"
              :class="{ active: activeTab === 'sandbox' }"
              @click="activeTab = 'sandbox'"
            >
              Test Sandbox
            </button>
          </div>
        </div>

        <div v-if="activeTab === 'source'" class="stack">
          <div class="grid-2">
            <BaseInput v-model="formName" label="Display Name" />
            <BaseInput v-model="formSummary" label="Summary" />
          </div>
          <label class="editor-label">JavaScript Source (exports `function run(input)`)</label>
          <textarea v-model="formCode" class="code-editor mono" rows="16" spellcheck="false" />
        </div>

        <div v-else-if="activeTab === 'schema'" class="stack">
          <label class="editor-label">JSON Schema</label>
          <textarea v-model="formSchemaJson" class="code-editor mono" rows="16" spellcheck="false" />
        </div>

        <div v-else class="stack">
          <label class="editor-label">Test Input (JSON)</label>
          <textarea v-model="testInputJson" class="code-editor mono" rows="6" spellcheck="false" />
          <div class="row">
            <BaseButton
              data-testid="run-helper-btn"
              variant="primary"
              size="sm"
              :loading="running"
              @click="runInSandbox"
            >
              <Play :size="14" />
              Run in Deno Sandbox
            </BaseButton>
            <BaseBadge v-if="lastResult" :tone="lastResult.ok ? 'online' : 'danger'">
              {{ lastResult.ok ? 'OK' : 'Error' }} · {{ lastResult.duration_ms }}ms
            </BaseBadge>
          </div>
          <pre v-if="lastResult" data-testid="helper-run-output" class="output-console mono">{{
            lastResult.ok
              ? JSON.stringify(lastResult.output, null, 2)
              : lastResult.error || 'Execution failed'
          }}</pre>
        </div>
      </BaseCard>

      <BaseCard v-else padding="lg">
        <div class="empty-state">
          <Wrench :size="26" />
          <p class="empty-state-title">Select a helper</p>
          <p class="muted">Choose a helper from the left rail or create a new custom helper.</p>
        </div>
      </BaseCard>
    </div>

    <!-- New Helper Modal -->
    <BaseModal :open="createOpen" title="New Custom Helper" @close="createOpen = false">
      <form id="create-helper-form" class="stack" @submit.prevent="createHelper">
        <BaseInput v-model="newId" label="Helper ID" placeholder="slug_case_id" monospace />
        <BaseInput v-model="newName" label="Display Name" placeholder="Unit Converter" />
        <BaseInput v-model="newSummary" label="Summary" placeholder="Converts metric and imperial units" />
      </form>
      <template #footer>
        <BaseButton variant="ghost" size="sm" @click="createOpen = false">Cancel</BaseButton>
        <BaseButton variant="primary" size="sm" type="submit" form="create-helper-form" :loading="saving">
          Create Helper
        </BaseButton>
      </template>
    </BaseModal>

    <!-- Delete Confirmation Modal -->
    <BaseModal
      :open="deleteOpen"
      :title="`Delete ${selectedHelper?.name ?? 'Helper'}`"
      destructive
      @close="deleteOpen = false"
    >
      <p>
        Permanently delete custom helper <strong>{{ selectedHelper?.name }}</strong>
        (<span class="mono">{{ selectedHelper?.id }}</span>)?
      </p>
      <template #footer>
        <BaseButton variant="ghost" size="sm" @click="deleteOpen = false">Cancel</BaseButton>
        <BaseButton variant="danger" size="sm" :loading="saving" @click="confirmDelete">
          Delete Helper
        </BaseButton>
      </template>
    </BaseModal>
  </div>
</template>

<style scoped>
.helpers-page {
  width: 100%;
  max-width: var(--page-max-width);
  margin: 0 auto;
}
.mcp-toolbar {
  gap: var(--space-3);
  flex-wrap: wrap;
}
.mcp-filters {
  flex: 1;
  min-width: 240px;
}
.mcp-search {
  max-width: 280px;
}
.mcp-tool-name {
  font-weight: 600;
  font-size: var(--text-sm);
}
.mcp-toggles {
  gap: var(--space-3);
  flex-shrink: 0;
}
.mcp-toggle-lbl {
  gap: 6px;
  font-size: var(--text-xs);
  cursor: pointer;
}
.studio-grid {
  display: grid;
  grid-template-columns: 244px minmax(0, 1fr);
  gap: var(--space-3);
  align-items: start;
}
.search-box {
  position: relative;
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
.helper-list {
  gap: var(--space-2);
}
.helper-item {
  width: 100%;
  text-align: left;
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 8px 10px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  cursor: pointer;
  transition: border-color var(--transition-fast), background var(--transition-fast);
}
.helper-item:hover {
  border-color: var(--border-strong);
  background: var(--bg-elevated);
}
.helper-item.active {
  border-color: color-mix(in srgb, var(--accent-primary) 35%, transparent);
  background: var(--accent-soft);
}
.helper-name {
  font-size: var(--text-sm);
}
.helper-summary {
  font-size: var(--text-xs);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.workbench-header {
  padding-bottom: var(--space-3);
  border-bottom: 1px solid var(--border-subtle);
}
.editor-label {
  font-size: var(--text-xs);
  font-weight: 500;
  color: var(--text-secondary);
}
.code-editor {
  width: 100%;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: var(--space-3);
  font-size: var(--text-xs);
  line-height: 1.5;
  resize: vertical;
}
.code-editor:focus {
  outline: none;
  border-color: var(--accent-primary);
}
.output-console {
  background: var(--bg-canvas);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: var(--space-3);
  font-size: var(--text-xs);
  overflow-x: auto;
  margin: 0;
}
@media (max-width: 900px) {
  .studio-grid {
    grid-template-columns: 1fr;
  }
}
.mcp-tool-list {
  display: flex;
  flex-direction: column;
}
.mcp-tool-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: 9px 12px;
  border-bottom: 1px solid var(--border-subtle);
  transition: background var(--transition-fast);
}
.mcp-tool-row:last-child {
  border-bottom: none;
}
.mcp-tool-row:hover {
  background: var(--bg-hover);
}
.mcp-tool-info {
  min-width: 0;
  flex: 1;
}
.mcp-tool-desc {
  font-size: 12px;
  margin-top: 3px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
