<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { Check, Lock, Pencil, Plus, X } from 'lucide-vue-next';
import BaseButton from '@/components/base/BaseButton.vue';
import { useApi } from '@/composables/useApi';
import { useUiStore } from '@/stores/ui';

export interface EntityPropSchemaField {
  key: string;
  label: string;
  kind: 'string' | 'number' | 'list';
}

export interface PropertyEditorEntity {
  id: string;
  entity_type: string;
  properties?: Record<string, unknown>;
  locked_fields?: string[];
}

const props = defineProps<{
  entity: PropertyEditorEntity;
  schemaFields: EntityPropSchemaField[];
}>();

const emit = defineEmits<{
  (e: 'updated'): void;
  (e: 'release-lock', field: string): void;
}>();

const { request } = useApi();
const ui = useUiStore();

const editingPropKey = ref<string | null>(null);
const editingPropValue = ref('');
const savingProp = ref(false);
const addingCustomProp = ref(false);
const customPropKey = ref('');
const customPropVal = ref('');

watch(
  () => props.entity.id,
  () => {
    editingPropKey.value = null;
    editingPropValue.value = '';
    addingCustomProp.value = false;
  },
);

const propRows = computed(() => {
  const entProps =
    props.entity.properties && typeof props.entity.properties === 'object'
      ? props.entity.properties
      : {};
  const locked = new Set(props.entity.locked_fields ?? []);
  const seen = new Set<string>();
  const rows: Array<{
    key: string;
    label: string;
    kind: 'string' | 'number' | 'list';
    value: string;
    missing: boolean;
    locked: boolean;
  }> = [];

  for (const sf of props.schemaFields) {
    seen.add(sf.key);
    const raw = entProps[sf.key];
    const hasVal =
      raw !== undefined &&
      raw !== null &&
      (Array.isArray(raw) ? raw.length > 0 : String(raw).trim() !== '');
    rows.push({
      key: sf.key,
      label: sf.label,
      kind: sf.kind,
      value: Array.isArray(raw) ? raw.join(', ') : raw != null ? String(raw) : '',
      missing: !hasVal,
      locked: locked.has(`properties.${sf.key}`) || locked.has(sf.key),
    });
  }
  for (const [key, raw] of Object.entries(entProps)) {
    if (seen.has(key)) continue;
    const hasVal =
      raw !== undefined &&
      raw !== null &&
      (Array.isArray(raw) ? raw.length > 0 : String(raw).trim() !== '');
    rows.push({
      key,
      label: key.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase()),
      kind: Array.isArray(raw) ? 'list' : typeof raw === 'number' ? 'number' : 'string',
      value: Array.isArray(raw) ? raw.join(', ') : raw != null ? String(raw) : '',
      missing: !hasVal,
      locked: locked.has(`properties.${key}`) || locked.has(key),
    });
  }
  return rows;
});

const filledCount = computed(() => propRows.value.filter((p) => !p.missing).length);
const missingCount = computed(() => propRows.value.filter((p) => p.missing).length);

function startEditProp(key: string, currentValue: string) {
  editingPropKey.value = key;
  editingPropValue.value = currentValue;
}

function cancelEditProp() {
  editingPropKey.value = null;
  editingPropValue.value = '';
}

function coercePropInput(raw: string, kind: 'string' | 'number' | 'list'): unknown {
  const trimmed = raw.trim();
  if (kind === 'list') {
    return trimmed
      ? trimmed
          .split(',')
          .map((s) => s.trim())
          .filter(Boolean)
      : [];
  }
  if (kind === 'number') {
    const n = Number(trimmed);
    return Number.isFinite(n) && trimmed !== '' ? n : trimmed;
  }
  return trimmed;
}

async function saveEditProp(key: string, kind: 'string' | 'number' | 'list') {
  const val = coercePropInput(editingPropValue.value, kind);
  if (typeof val === 'string' && !val) {
    cancelEditProp();
    return;
  }
  savingProp.value = true;
  try {
    await request(`/api/v1/memory/entities/${encodeURIComponent(props.entity.id)}/properties`, {
      method: 'PATCH',
      body: JSON.stringify({ properties: { [key]: val } }),
    });
    cancelEditProp();
    ui.showToast(`Saved ${key} (locked from Harvest)`, 'success');
    emit('updated');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    savingProp.value = false;
  }
}

async function saveCustomProp() {
  const key = customPropKey.value
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9_]+/g, '_');
  const val = customPropVal.value.trim();
  if (!key || !val) return;
  savingProp.value = true;
  try {
    await request(`/api/v1/memory/entities/${encodeURIComponent(props.entity.id)}/properties`, {
      method: 'PATCH',
      body: JSON.stringify({ properties: { [key]: val } }),
    });
    customPropKey.value = '';
    customPropVal.value = '';
    addingCustomProp.value = false;
    ui.showToast(`Added ${key} (locked from Harvest)`, 'success');
    emit('updated');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    savingProp.value = false;
  }
}
</script>

<template>
  <div class="inspector-scroll">
    <div v-if="missingCount > 0" class="props-summary-bar">
      <span class="muted">{{ filledCount }} filled · {{ missingCount }} missing</span>
    </div>
    <div v-if="propRows.length === 0" class="muted empty-hint">
      No key-value properties yet.
    </div>
    <div v-else class="insp-props">
      <div
        v-for="prop in propRows"
        :key="prop.key"
        class="prop-row"
        :class="{ 'prop-missing': prop.missing }"
      >
        <span class="mono muted prop-key" :title="prop.key">{{ prop.label }}</span>
        <div v-if="editingPropKey === prop.key" class="prop-edit-row">
          <input
            v-model="editingPropValue"
            type="text"
            class="prop-edit-input"
            :placeholder="prop.kind === 'list' ? 'comma-separated...' : `Enter ${prop.label.toLowerCase()}...`"
            @keyup.enter="saveEditProp(prop.key, prop.kind)"
            @keyup.escape="cancelEditProp"
          />
          <button
            type="button"
            class="icon-btn"
            title="Save & lock"
            :disabled="savingProp"
            @click="saveEditProp(prop.key, prop.kind)"
          >
            <Check :size="12" />
          </button>
          <button type="button" class="icon-btn" title="Cancel" @click="cancelEditProp">
            <X :size="12" />
          </button>
        </div>
        <span v-else class="prop-val">
          <template v-if="!prop.missing">
            <span>{{ prop.value }}</span>
            <button
              type="button"
              class="icon-btn prop-action-btn"
              title="Edit property (locks from Harvest)"
              @click="startEditProp(prop.key, prop.value)"
            >
              <Pencil :size="11" />
            </button>
            <button
              v-if="prop.locked"
              type="button"
              class="icon-btn"
              title="User-locked (protected from Harvest). Click to unlock."
              @click="emit('release-lock', `properties.${prop.key}`)"
            >
              <Lock :size="11" />
            </button>
          </template>
          <button
            v-else
            type="button"
            class="prop-fill-btn"
            title="Click to fill manually (locks from Harvest)"
            @click="startEditProp(prop.key, '')"
          >
            + Fill
          </button>
        </span>
      </div>
    </div>

    <div class="custom-prop-wrap">
      <div v-if="addingCustomProp" class="custom-prop-form">
        <input
          v-model="customPropKey"
          type="text"
          class="prop-edit-input"
          placeholder="field_name"
        />
        <input
          v-model="customPropVal"
          type="text"
          class="prop-edit-input"
          placeholder="value"
          @keyup.enter="saveCustomProp"
          @keyup.escape="addingCustomProp = false"
        />
        <div class="row" style="gap: 4px">
          <BaseButton size="sm" variant="primary" :loading="savingProp" @click="saveCustomProp">
            Save
          </BaseButton>
          <BaseButton size="sm" variant="ghost" @click="addingCustomProp = false">
            Cancel
          </BaseButton>
        </div>
      </div>
      <button v-else type="button" class="link-btn" @click="addingCustomProp = true">
        <Plus :size="11" />
        Add custom field
      </button>
    </div>
  </div>
</template>

<style scoped>
.props-summary-bar {
  font-size: 11px;
  margin-bottom: var(--space-2);
}
.insp-props {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.prop-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-2);
  font-size: 12px;
  padding: 4px 0;
  border-bottom: 1px solid var(--border-subtle);
}
.prop-row.prop-missing .prop-key {
  opacity: 0.65;
}
.prop-key {
  flex-shrink: 0;
  font-size: 11px;
}
.prop-val {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  text-align: right;
  word-break: break-word;
}
.prop-fill-btn {
  border: 1px dashed var(--border-strong);
  background: transparent;
  color: var(--text-secondary);
  font-size: 11px;
  padding: 1px 7px;
  border-radius: var(--radius-sm);
  cursor: pointer;
}
.prop-fill-btn:hover {
  border-color: var(--accent-primary);
  color: var(--accent-primary);
}
.prop-action-btn {
  opacity: 0.55;
}
.prop-row:hover .prop-action-btn {
  opacity: 1;
}
.prop-edit-row {
  display: flex;
  align-items: center;
  gap: 4px;
  flex: 1;
  min-width: 0;
}
.prop-edit-input {
  width: 100%;
  min-width: 0;
  padding: 3px 6px;
  font-size: 12px;
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  background: var(--bg-canvas);
  color: var(--text-primary);
}
.prop-edit-input:focus {
  outline: none;
  border-color: var(--accent-primary);
}
.custom-prop-wrap {
  margin-top: var(--space-3);
  padding-top: var(--space-2);
  border-top: 1px solid var(--border-subtle);
}
.custom-prop-form {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
</style>
