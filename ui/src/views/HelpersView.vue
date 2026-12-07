<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { Play, Plus, Save, Trash2, Wrench } from 'lucide-vue-next';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import BaseCard from '@/components/base/BaseCard.vue';
import BaseInput from '@/components/base/BaseInput.vue';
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

const creatingNew = ref(false);
const selectedId = ref<string | null>(null);

// Editor form state
const formId = ref('');
const formName = ref('');
const formSummary = ref('');
const formCode = ref(DEFAULT_NEW_CODE);
const formSchemaJson = ref(DEFAULT_NEW_SCHEMA);

// Sandbox test runner state
const testInputJson = ref('{}');
const lastResult = ref<HelperRunResult | null>(null);

const selectedHelper = computed(
  () => helpers.value.find((h) => h.id === selectedId.value) ?? null,
);

function selectHelper(item: HelperItem) {
  creatingNew.value = false;
  selectedId.value = item.id;
  formId.value = item.id;
  formName.value = item.name;
  formSummary.value = item.summary;
  formCode.value = item.code_source;
  formSchemaJson.value = JSON.stringify(item.input_schema ?? {}, null, 2);
  lastResult.value = null;
}

function startNewHelper() {
  creatingNew.value = true;
  selectedId.value = null;
  formId.value = '';
  formName.value = '';
  formSummary.value = '';
  formCode.value = DEFAULT_NEW_CODE;
  formSchemaJson.value = DEFAULT_NEW_SCHEMA;
  testInputJson.value = '{"value": "hello"}';
  lastResult.value = null;
}

async function loadHelpers() {
  loading.value = true;
  try {
    const res = await request<{ items: HelperItem[]; deno_available: boolean }>('/api/v1/helpers');
    helpers.value = res.items;
    denoAvailable.value = res.deno_available;
    if (!creatingNew.value && res.items.length > 0) {
      const target = res.items.find((h) => h.id === selectedId.value) ?? res.items[0];
      selectHelper(target);
    }
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    loading.value = false;
  }
}

async function saveHelper() {
  let parsedSchema: Record<string, unknown>;
  try {
    parsedSchema = JSON.parse(formSchemaJson.value || '{}') as Record<string, unknown>;
  } catch {
    ui.showToast('Input schema must be valid JSON', 'danger');
    return;
  }

  saving.value = true;
  try {
    if (creatingNew.value) {
      const created = await request<HelperItem>('/api/v1/helpers', {
        method: 'POST',
        body: JSON.stringify({
          id: formId.value.trim(),
          name: formName.value.trim(),
          summary: formSummary.value.trim(),
          code_source: formCode.value,
          input_schema: parsedSchema,
        }),
      });
      ui.showToast(`Created helper ${created.id}`, 'success');
      creatingNew.value = false;
      selectedId.value = created.id;
    } else if (selectedId.value) {
      await request<HelperItem>(`/api/v1/helpers/${encodeURIComponent(selectedId.value)}`, {
        method: 'PUT',
        body: JSON.stringify({
          name: formName.value.trim(),
          summary: formSummary.value.trim(),
          code_source: formCode.value,
          input_schema: parsedSchema,
        }),
      });
      ui.showToast(`Saved helper ${selectedId.value}`, 'success');
    }
    await loadHelpers();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    saving.value = false;
  }
}

async function deleteSelected() {
  if (!selectedHelper.value || selectedHelper.value.builtin) return;
  saving.value = true;
  try {
    const id = selectedHelper.value.id;
    await request(`/api/v1/helpers/${encodeURIComponent(id)}`, { method: 'DELETE' });
    ui.showToast(`Deleted helper ${id}`, 'info');
    selectedId.value = null;
    await loadHelpers();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    saving.value = false;
  }
}

async function runInSandbox() {
  if (!selectedId.value) {
    ui.showToast('Save the helper before running it in the sandbox', 'info');
    return;
  }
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

onMounted(() => {
  void loadHelpers();
});
</script>

<template>
  <div class="stack">
    <div class="row-between">
      <div>
        <h2>Tool Shed — Sandboxed JS Helpers</h2>
        <p class="muted">
          Deterministic zero-permission Deno functions (2s timeout, 64 MB cap) shared via
          <code>helpers-mcp</code>.
        </p>
      </div>
      <div class="row">
        <BaseBadge :tone="denoAvailable ? 'online' : 'approval'">
          {{ denoAvailable ? 'Deno Sandbox Ready' : 'Deno Not Found on PATH' }}
        </BaseBadge>
        <BaseButton size="sm" data-testid="new-helper-btn" @click="startNewHelper">
          <Plus :size="14" />
          New Helper
        </BaseButton>
      </div>
    </div>

    <div class="shed-grid">
      <!-- Left: Helper Roster -->
      <BaseCard title="Registered Helpers">
        <div v-if="loading" class="muted">Loading helpers…</div>
        <div v-else class="helper-list">
          <button
            v-for="item in helpers"
            :key="item.id"
            type="button"
            class="helper-item"
            :class="{ active: !creatingNew && selectedId === item.id }"
            :data-testid="`helper-item-${item.id}`"
            @click="selectHelper(item)"
          >
            <div class="row-between">
              <strong class="helper-name">
                <Wrench :size="13" />
                {{ item.name }}
              </strong>
              <BaseBadge v-if="item.builtin" tone="neutral">OOB</BaseBadge>
            </div>
            <div class="mono helper-id">{{ item.id }}</div>
            <p class="muted helper-summary">{{ item.summary }}</p>
          </button>
        </div>
      </BaseCard>

      <!-- Right: Editor + Sandbox Runner -->
      <div class="stack">
        <BaseCard :title="creatingNew ? 'Create JS Helper' : `Edit Helper: ${formId}`">
          <div class="stack">
            <div class="grid-2">
              <BaseInput
                v-model="formId"
                label="Helper ID (lowercase slug)"
                placeholder="e.g. csv_to_json"
                :disabled="!creatingNew"
                data-testid="helper-id-input"
              />
              <BaseInput
                v-model="formName"
                label="Display Name"
                placeholder="CSV to JSON"
                data-testid="helper-name-input"
              />
            </div>

            <BaseInput
              v-model="formSummary"
              label="Summary"
              placeholder="Pure deterministic helper description"
            />

            <label class="field-label">
              <span>JavaScript Source (<code>function run(input)</code>)</span>
              <textarea
                v-model="formCode"
                class="code-area mono"
                rows="10"
                spellcheck="false"
                data-testid="helper-code-input"
              />
            </label>

            <label class="field-label">
              <span>Input JSON Schema</span>
              <textarea
                v-model="formSchemaJson"
                class="code-area mono"
                rows="5"
                spellcheck="false"
              />
            </label>

            <div class="row-between">
              <BaseButton
                v-if="selectedHelper && !selectedHelper.builtin && !creatingNew"
                variant="danger"
                size="sm"
                :disabled="saving"
                @click="deleteSelected"
              >
                <Trash2 :size="14" />
                Delete
              </BaseButton>
              <span v-else />
              <BaseButton
                size="sm"
                :disabled="saving"
                data-testid="save-helper-btn"
                @click="saveHelper"
              >
                <Save :size="14" />
                {{ creatingNew ? 'Create Helper' : 'Save Changes' }}
              </BaseButton>
            </div>
          </div>
        </BaseCard>

        <BaseCard title="Sandbox Test Runner">
          <div class="stack">
            <label class="field-label">
              <span>Test Input JSON</span>
              <textarea
                v-model="testInputJson"
                class="code-area mono"
                rows="3"
                spellcheck="false"
                data-testid="helper-test-input"
              />
            </label>

            <div class="row">
              <BaseButton
                size="sm"
                :disabled="running || creatingNew || !selectedId"
                data-testid="run-helper-btn"
                @click="runInSandbox"
              >
                <Play :size="14" />
                {{ running ? 'Running…' : 'Run in Sandbox' }}
              </BaseButton>
              <span v-if="lastResult" class="mono muted result-meta">
                {{ lastResult.ok ? 'OK' : 'ERROR' }} · {{ lastResult.duration_ms }} ms
              </span>
            </div>

            <pre
              v-if="lastResult"
              class="result-box mono"
              :class="{ 'result-err': !lastResult.ok }"
              data-testid="helper-run-output"
            >{{ lastResult.ok ? JSON.stringify(lastResult.output, null, 2) : lastResult.error }}</pre>
          </div>
        </BaseCard>
      </div>
    </div>
  </div>
</template>

<style scoped>
.shed-grid {
  display: grid;
  grid-template-columns: 300px 1fr;
  gap: var(--space-4);
  align-items: start;
}
@media (max-width: 900px) {
  .shed-grid {
    grid-template-columns: 1fr;
  }
}
.helper-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
.helper-item {
  text-align: left;
  width: 100%;
  padding: var(--space-3);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
  color: var(--text-primary);
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 4px;
  transition: border-color var(--transition-fast);
}
.helper-item:hover,
.helper-item.active {
  border-color: var(--accent-primary);
}
.helper-name {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--text-sm);
}
.helper-id {
  font-size: var(--text-xs);
  color: var(--text-muted);
}
.helper-summary {
  font-size: var(--text-xs);
  margin: 0;
}
.field-label {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
  font-size: var(--text-xs);
  color: var(--text-secondary);
}
.code-area {
  width: 100%;
  padding: var(--space-2);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  background: var(--bg-canvas);
  color: var(--text-primary);
  font-size: var(--text-xs);
  resize: vertical;
}
.result-meta {
  font-size: var(--text-xs);
}
.result-box {
  margin: 0;
  padding: var(--space-3);
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-canvas);
  color: var(--text-primary);
  font-size: var(--text-xs);
  overflow-x: auto;
}
.result-box.result-err {
  border-color: var(--status-danger);
  color: var(--status-danger);
}
</style>
