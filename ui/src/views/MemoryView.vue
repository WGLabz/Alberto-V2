<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue';
import {
  Database,
  FileText,
  Focus,
  LayoutGrid,
  Link2,
  List,
  Lock,
  Network,
  Plus,
  RefreshCw,
  Save,
  Search,
  Sparkles,
  Trash2,
  X,
} from 'lucide-vue-next';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import BaseInput from '@/components/base/BaseInput.vue';
import BaseModal from '@/components/base/BaseModal.vue';
import MarkdownViewer from '@/components/base/MarkdownViewer.vue';
import EntityPropertyEditor, {
  type EntityPropSchemaField,
} from '@/components/memory/EntityPropertyEditor.vue';
import KnowledgeGraphExplorer, {
  type GraphEdgeItem,
  type GraphFactItem,
  type GraphNodeItem,
  type GraphSnapshotResponse,
} from '@/components/memory/KnowledgeGraphExplorer.vue';
import { entityTypeColor } from '@/components/memory/entityTypeColors';
import { ApiError, useApi } from '@/composables/useApi';
import { useAuthStore } from '@/stores/auth';
import { useUiStore } from '@/stores/ui';

interface MemoryHit {
  id?: string;
  statement?: string;
  text?: string;
  source_tier?: number;
  score?: number;
  conflict?: boolean;
}

interface DocumentSummary {
  doc_id: string;
  rel_path: string;
  title: string;
  scope: string;
  owner_id: string;
  content_hash: string;
}

interface DocumentDetail extends DocumentSummary {
  body: string;
  tags?: string[];
}

interface VectorEntryRow {
  vec_id: string;
  source_id: string;
  source_kind: string;
  scope_key: string;
  status: string;
  document_text: string;
  dims: number;
  metadata: Record<string, unknown>;
}

interface VectorOverviewResponse {
  active_collection: string;
  model_name: string;
  dimensions: number;
  provider: string;
  total_vectors: number;
  by_kind: Record<string, number>;
  entries: VectorEntryRow[];
}

interface SynthesisResponse {
  synthesis_id: string;
  topic: string;
  summary: string;
  applied_scopes: string[];
  sources_consulted: string[];
  saved_doc_id: string | null;
  saved_rel_path: string | null;
  backend: string;
  duration_ms: number;
}

const BASELINE_PREDICATES = [
  'PREFERS',
  'LOCATED_IN',
  'WORKS_ON',
  'DECIDED',
  'USES_TECHNOLOGY',
  'OWNED_BY',
  'DEPENDS_ON',
  'REPLACED',
  'RELATED_TO',
  'HAS_ATTRIBUTE',
];

const { request } = useApi();
const auth = useAuthStore();
const ui = useUiStore();

// Center workspace mode
const centerMode = ref<'overview' | 'graph' | 'note' | 'facts' | 'vectors'>('overview');
const graphTypeFilter = ref<string>('ALL');
const graphRefreshTick = ref(0);

// Vault data
const documents = ref<DocumentSummary[]>([]);
const entities = ref<GraphNodeItem[]>([]);
const edges = ref<GraphEdgeItem[]>([]);
const facts = ref<GraphFactItem[]>([]);
const vectorOverview = ref<VectorOverviewResponse | null>(null);

// Selection & Focus
const selectedEntityId = ref<string | null>(null);
const inspectorTab = ref<'props' | 'facts' | 'timeline'>('props');
const focusedEntityId = ref<string | null>(null);
const selectedDocId = ref<string | null>(null);
const agentNameById = ref<Record<string, string>>({});

async function loadAgentNames() {
  try {
    const res = await request<{ items: Array<{ id: string; name: string }> }>('/api/v1/agents');
    const map: Record<string, string> = {};
    for (const a of res.items ?? []) {
      map[a.id] = a.name || a.id;
    }
    agentNameById.value = map;
  } catch {
    // Non-fatal; fallback to owner_id
  }
}

function docOwnerLabel(doc: { scope?: string; owner_id?: string }): string | null {
  if (doc.scope !== 'agent_private' || !doc.owner_id) return null;
  return agentNameById.value[doc.owner_id] ?? doc.owner_id;
}

const householdDocuments = computed(() =>
  documents.value.filter((d) => d.scope !== 'agent_private'),
);
const botDocuments = computed(() =>
  documents.value.filter((d) => d.scope === 'agent_private'),
);

// Hybrid Search
const searchQuery = ref('');
const searchResults = ref<MemoryHit[]>([]);
const searching = ref(false);
const hasSearched = ref(false);

// Markdown Note Editor
const noteDocId = ref<string>('');
const noteRelPath = ref('global/profile.md');
const noteScope = ref<string>('global');
const noteOwnerId = ref<string>('system');
const noteTitle = ref('Owner Profile');
const noteBody = ref('# Owner Profile\n\nWrite durable notes here...');
const noteHash = ref<string | undefined>(undefined);
const conflictBanner = ref(false);
const savingNote = ref(false);

// Facts Composer & Filter
const showFactForm = ref(false);
const factFilter = ref<'all' | 'active' | 'historical'>('all');
const factSubject = ref('owner');
const factPredicate = ref('PREFERS');
const factObject = ref('');
const factStatement = ref('');
const savingFact = ref(false);
const rebuildingVectors = ref(false);

// Opt-in Deep Knowledge Synthesis (P4-M4-02)
const showSynthesisModal = ref(false);
const synthTopic = ref('');
const synthIncludeHistorical = ref(true);
const synthSaveNote = ref(false);
const synthSavePath = ref('');
const synthesizing = ref(false);
const synthesisResult = ref<SynthesisResponse | null>(null);

const selectedEntity = computed(
  () => entities.value.find((e) => e.id === selectedEntityId.value) ?? null,
);

const activeFactCount = computed(() => facts.value.filter((f) => f.active_at_as_of).length);

const entityTypeSummary = computed(() => {
  const counts = new Map<string, number>();
  for (const e of entities.value) {
    const t = e.entity_type || 'Entity';
    counts.set(t, (counts.get(t) ?? 0) + 1);
  }
  return Array.from(counts.entries())
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([type, count]) => ({ type, count, color: entityTypeColor(type) }));
});

function openGraphForType(entityType: string) {
  graphTypeFilter.value = entityType;
  centerMode.value = 'graph';
}

const entitySchemas = ref<Record<string, EntityPropSchemaField[]>>({});

async function loadEntitySchemas() {
  try {
    const res = await request<{ schemas: Record<string, EntityPropSchemaField[]> }>(
      '/api/v1/memory/schemas',
    );
    entitySchemas.value = res.schemas ?? {};
  } catch {
    // Non-fatal; inspector still renders raw properties
  }
}

async function loadInitialSnapshot() {
  try {
    const snap = await request<GraphSnapshotResponse>('/api/v1/memory/graph?include_historical=true');
    onSnapshotLoaded(snap);
  } catch {
    // Graph tab will retry on mount
  }
}

const selectedEntitySchemaFields = computed(() => {
  const ent = selectedEntity.value;
  return ent ? (entitySchemas.value[ent.entity_type] ?? []) : [];
});

const selectedEntityPropSummary = computed(() => {
  const ent = selectedEntity.value;
  if (!ent) return { filled: 0, total: 0 };
  const props = ent.properties && typeof ent.properties === 'object' ? ent.properties : {};
  const keys = new Set<string>([
    ...selectedEntitySchemaFields.value.map((f) => f.key),
    ...Object.keys(props),
  ]);
  let filled = 0;
  for (const k of keys) {
    const raw = (props as Record<string, unknown>)[k];
    if (
      raw !== undefined &&
      raw !== null &&
      (Array.isArray(raw) ? raw.length > 0 : String(raw).trim() !== '')
    ) {
      filled += 1;
    }
  }
  return { filled, total: keys.size };
});

async function onEntityPropertiesUpdated() {
  graphRefreshTick.value += 1;
  await loadInitialSnapshot();
}

async function releaseLock(targetType: 'entity' | 'fact', targetId: string, field?: string) {
  try {
    await request('/api/v1/memory/locks/release', {
      method: 'POST',
      body: JSON.stringify({
        target_type: targetType,
        target_id: targetId,
        ...(field ? { field } : {}),
      }),
    });
    ui.showToast('Lock released — Harvest can update this value again', 'success');
    graphRefreshTick.value += 1;
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

const entityLabelMap = computed(() => {
  const map = new Map<string, string>();
  for (const e of entities.value) {
    map.set(e.id, e.label);
    map.set(e.id.toLowerCase(), e.label);
  }
  return map;
});

function entityLabel(id: string): string {
  if (!id) return '';
  return entityLabelMap.value.get(id) ?? entityLabelMap.value.get(id.toLowerCase()) ?? id;
}

function cleanStatement(stmt: string): string {
  return stmt.replace(/\bent_[0-9A-Za-z]{10,}\b/g, (m) => entityLabel(m));
}

const inspectorFacts = computed(() => {
  if (!selectedEntityId.value) return [];
  return facts.value.filter(
    (f) =>
      f.active_at_as_of &&
      (f.subject_id === selectedEntityId.value || f.object_id === selectedEntityId.value),
  );
});

const inspectorTimelineFacts = computed(() => {
  if (!selectedEntityId.value) return [];
  return facts.value.filter(
    (f) => f.subject_id === selectedEntityId.value || f.object_id === selectedEntityId.value,
  );
});

const entityScopedFacts = computed(() => {
  if (!selectedEntityId.value) return facts.value;
  return facts.value.filter(
    (f) => f.subject_id === selectedEntityId.value || f.object_id === selectedEntityId.value,
  );
});

const entityActiveFactCount = computed(
  () => entityScopedFacts.value.filter((f) => f.active_at_as_of).length,
);
const entityHistoricalFactCount = computed(
  () => entityScopedFacts.value.filter((f) => !f.active_at_as_of).length,
);

const ledgerFacts = computed(() => {
  const list = entityScopedFacts.value;
  if (factFilter.value === 'active') return list.filter((f) => f.active_at_as_of);
  if (factFilter.value === 'historical') return list.filter((f) => !f.active_at_as_of);
  return list;
});

async function loadDocuments() {
  try {
    const res = await request<{ items: DocumentSummary[] }>('/api/v1/memory/documents');
    documents.value = res.items;
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function loadVectors() {
  if (!auth.isOwner) return;
  try {
    vectorOverview.value = await request<VectorOverviewResponse>('/api/v1/memory/vectors');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

function jumpToVectorSource(entry: VectorEntryRow) {
  if (entry.source_kind === 'markdown') {
    const relPath = String(entry.metadata?.rel_path ?? '');
    if (relPath) {
      void openDocument(relPath);
      return;
    }
  }
  const subj = String(entry.metadata?.subject_id ?? '');
  if (subj) {
    selectedEntityId.value = subj;
    centerMode.value = 'graph';
    return;
  }
  centerMode.value = 'facts';
}

async function openDocument(relPath: string) {
  conflictBanner.value = false;
  try {
    const encoded = relPath.split('/').map(encodeURIComponent).join('/');
    const doc = await request<DocumentDetail>(`/api/v1/memory/documents/${encoded}`);
    noteDocId.value = doc.doc_id;
    selectedDocId.value = doc.doc_id;
    noteRelPath.value = doc.rel_path;
    noteScope.value = doc.scope || 'global';
    noteOwnerId.value = doc.owner_id || 'system';
    noteTitle.value = doc.title;
    noteBody.value = doc.body;
    noteHash.value = doc.content_hash;
    centerMode.value = 'note';
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

function startNewNote() {
  selectedDocId.value = null;
  noteDocId.value = '';
  noteRelPath.value = `global/note-${Date.now().toString(36)}.md`;
  noteScope.value = 'global';
  noteOwnerId.value = 'system';
  noteTitle.value = 'Untitled Note';
  noteBody.value = '# Untitled Note\n\n';
  noteHash.value = undefined;
  conflictBanner.value = false;
  centerMode.value = 'note';
}

async function saveNote() {
  savingNote.value = true;
  conflictBanner.value = false;
  try {
    const idParam = noteDocId.value || `doc_${Date.now().toString(36)}`;
    const res = await request<{ doc_id: string; rel_path: string; content_hash: string }>(
      `/api/v1/memory/documents/${encodeURIComponent(idParam)}`,
      {
        method: 'PUT',
        body: JSON.stringify({
          rel_path: noteRelPath.value.trim(),
          title: noteTitle.value.trim() || 'Untitled',
          scope: noteScope.value,
          owner_id: noteOwnerId.value,
          body: noteBody.value,
          if_match_hash: noteHash.value,
        }),
      },
    );
    noteDocId.value = res.doc_id;
    selectedDocId.value = res.doc_id;
    noteHash.value = res.content_hash;
    ui.showToast(`Saved ${res.rel_path}`, 'success');
    await loadDocuments();
  } catch (err) {
    if (err instanceof ApiError && err.status === 409) {
      conflictBanner.value = true;
    }
    ui.showToast((err as Error).message, 'danger');
  } finally {
    savingNote.value = false;
  }
}

async function forgetCurrentNote() {
  if (!noteDocId.value) return;
  try {
    const qs = new URLSearchParams({
      target_kind: 'document',
      scope: noteScope.value,
      owner_id: noteOwnerId.value,
      rel_path: noteRelPath.value,
    });
    await request(`/api/v1/memory/records/${encodeURIComponent(noteDocId.value)}?${qs.toString()}`, {
      method: 'DELETE',
    });
    ui.showToast(`Tombstoned ${noteRelPath.value}`, 'info');
    startNewNote();
    await loadDocuments();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function runSearch() {
  const q = searchQuery.value.trim();
  if (!q) {
    clearSearch();
    return;
  }
  searching.value = true;
  hasSearched.value = true;
  try {
    const res = await request<{ items?: MemoryHit[]; results?: MemoryHit[] }>(
      `/api/v1/memory/search?q=${encodeURIComponent(q)}`,
    );
    searchResults.value = res.items ?? res.results ?? [];
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    searching.value = false;
  }
}

function clearSearch() {
  searchQuery.value = '';
  searchResults.value = [];
  hasSearched.value = false;
}

function onSnapshotLoaded(snap: GraphSnapshotResponse) {
  entities.value = snap.nodes;
  edges.value = snap.edges;
  facts.value = snap.facts;
}

function selectEntity(ent: GraphNodeItem | null) {
  selectedEntityId.value = ent?.id ?? null;
  if (ent) {
    factSubject.value = ent.id;
  }
}

function focusSelectedEntity() {
  if (!selectedEntityId.value) return;
  focusedEntityId.value = selectedEntityId.value;
  centerMode.value = 'graph';
}

function openFactComposer(subject?: string) {
  if (subject) factSubject.value = subject;
  showFactForm.value = true;
  centerMode.value = 'facts';
}

async function saveFact() {
  if (!factSubject.value.trim() || !factStatement.value.trim()) return;
  savingFact.value = true;
  try {
    await request('/api/v1/memory/facts', {
      method: 'POST',
      body: JSON.stringify({
        subject_id: factSubject.value.trim(),
        object_id: factObject.value.trim(),
        predicate: factPredicate.value,
        statement: factStatement.value.trim(),
      }),
    });
    ui.showToast('Fact remembered in Graph', 'success');
    factStatement.value = '';
    factObject.value = '';
    showFactForm.value = false;
    graphRefreshTick.value += 1;
    // Also refresh facts if not currently on graph tab
    if (centerMode.value !== 'graph') {
      const snap = await request<GraphSnapshotResponse>('/api/v1/memory/graph');
      onSnapshotLoaded(snap);
    }
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    savingFact.value = false;
  }
}

async function forgetFact(factId: string) {
  try {
    await request(`/api/v1/memory/records/${encodeURIComponent(factId)}?target_kind=fact`, {
      method: 'DELETE',
    });
    ui.showToast('Fact tombstoned (never resurrects)', 'info');
    graphRefreshTick.value += 1;
    if (centerMode.value !== 'graph') {
      const snap = await request<GraphSnapshotResponse>('/api/v1/memory/graph');
      onSnapshotLoaded(snap);
    }
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function rebuildVectors() {
  rebuildingVectors.value = true;
  try {
    await request('/api/v1/memory/admin/rebuild-vectors', { method: 'POST' });
    ui.showToast('Vector index rebuilt from authoritative SoT', 'success');
    await loadVectors();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    rebuildingVectors.value = false;
  }
}

function openSynthesisModal() {
  synthesisResult.value = null;
  showSynthesisModal.value = true;
}

async function runDeepSynthesis() {
  const topic = synthTopic.value.trim();
  if (!topic) return;
  synthesizing.value = true;
  try {
    const res = await request<SynthesisResponse>('/api/v1/memory/synthesize', {
      method: 'POST',
      body: JSON.stringify({
        topic,
        include_historical: synthIncludeHistorical.value,
        save_note: synthSaveNote.value,
        save_rel_path: synthSaveNote.value && synthSavePath.value.trim() ? synthSavePath.value.trim() : null,
      }),
    });
    synthesisResult.value = res;
    ui.showToast(
      res.saved_rel_path
        ? `Synthesized & saved to ${res.saved_rel_path}`
        : `Synthesized from ${res.sources_consulted.length} sources`,
      'success',
    );
    if (res.saved_rel_path) {
      await loadDocuments();
      await loadVectors();
    }
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    synthesizing.value = false;
  }
}

function openSynthesizedNote() {
  const rel = synthesisResult.value?.saved_rel_path;
  if (!rel) return;
  showSynthesisModal.value = false;
  void openDocument(rel);
}

const MEM_SIDEBAR_W_KEY = 'alberto_memory_sidebar_w';
const MEM_INSPECTOR_W_KEY = 'alberto_memory_inspector_w';
const workspaceEl = ref<HTMLElement | null>(null);
const sidebarWidth = ref<number>(
  Math.min(340, Math.max(180, Number(localStorage.getItem(MEM_SIDEBAR_W_KEY) || 220))),
);
const inspectorWidth = ref<number>(
  Math.min(440, Math.max(220, Number(localStorage.getItem(MEM_INSPECTOR_W_KEY) || 272))),
);
const draggingPane = ref<'left' | 'right' | null>(null);

function startResize(which: 'left' | 'right') {
  draggingPane.value = which;
}

function resetPaneWidth(which: 'left' | 'right') {
  if (which === 'left') {
    sidebarWidth.value = 220;
    localStorage.setItem(MEM_SIDEBAR_W_KEY, '220');
  } else {
    inspectorWidth.value = 272;
    localStorage.setItem(MEM_INSPECTOR_W_KEY, '272');
  }
}

function onPointerMove(ev: MouseEvent) {
  if (!draggingPane.value || !workspaceEl.value) return;
  const rect = workspaceEl.value.getBoundingClientRect();
  const minCenter = 340;
  if (draggingPane.value === 'left') {
    const maxLeft = Math.min(340, Math.max(180, rect.width - inspectorWidth.value - minCenter - 20));
    const next = Math.round(ev.clientX - rect.left);
    sidebarWidth.value = Math.min(maxLeft, Math.max(180, next));
  } else {
    const maxRight = Math.min(440, Math.max(220, rect.width - sidebarWidth.value - minCenter - 20));
    const next = Math.round(rect.right - ev.clientX);
    inspectorWidth.value = Math.min(maxRight, Math.max(220, next));
  }
}

function onPointerUp() {
  if (!draggingPane.value) return;
  localStorage.setItem(MEM_SIDEBAR_W_KEY, String(sidebarWidth.value));
  localStorage.setItem(MEM_INSPECTOR_W_KEY, String(inspectorWidth.value));
  draggingPane.value = null;
}

onMounted(() => {
  void loadEntitySchemas();
  void loadInitialSnapshot();
  void loadDocuments();
  void loadVectors();
  void loadAgentNames();
  window.addEventListener('mousemove', onPointerMove);
  window.addEventListener('mouseup', onPointerUp);
});

onUnmounted(() => {
  window.removeEventListener('mousemove', onPointerMove);
  window.removeEventListener('mouseup', onPointerUp);
});
</script>

<template>
  <div
    ref="workspaceEl"
    class="vault-workspace"
    :class="{ dragging: Boolean(draggingPane), 'has-inspector': Boolean(selectedEntity) }"
    :style="{ '--mem-right-w': `${inspectorWidth}px` }"
  >
    <!-- CENTER PANE: Mode Switcher + Overview / Graph / Note / Facts / Vectors -->
    <section class="vault-center">
      <header class="center-bar">
        <div class="mode-tabs" role="tablist">
          <button
            type="button"
            role="tab"
            class="mode-tab"
            :class="{ active: centerMode === 'overview' }"
            data-testid="tab-overview"
            @click="centerMode = 'overview'"
          >
            <LayoutGrid :size="14" />
            Overview
          </button>
          <button
            type="button"
            role="tab"
            class="mode-tab"
            :class="{ active: centerMode === 'graph' }"
            data-testid="tab-graph"
            @click="centerMode = 'graph'"
          >
            <Network :size="14" />
            Graph
          </button>
          <button
            type="button"
            role="tab"
            class="mode-tab"
            :class="{ active: centerMode === 'note' }"
            data-testid="tab-note"
            @click="centerMode = 'note'"
          >
            <FileText :size="14" />
            Notes ({{ documents.length }})
          </button>
          <button
            type="button"
            role="tab"
            class="mode-tab"
            :class="{ active: centerMode === 'facts' }"
            data-testid="tab-facts"
            @click="centerMode = 'facts'"
          >
            <List :size="14" />
            Facts ({{ facts.length }})
          </button>
          <button
            v-if="auth.isOwner"
            type="button"
            role="tab"
            class="mode-tab"
            :class="{ active: centerMode === 'vectors' }"
            data-testid="tab-vectors"
            @click="centerMode = 'vectors'; loadVectors()"
          >
            <Database :size="14" />
            Vectors ({{ vectorOverview?.total_vectors ?? 0 }})
          </button>
        </div>

        <div class="row">
          <BaseButton
            size="sm"
            variant="secondary"
            data-testid="deep-synthesis-btn"
            @click="openSynthesisModal"
          >
            <Sparkles :size="13" />
            Deep Synthesis
          </BaseButton>
          <BaseButton size="sm" variant="secondary" data-testid="add-fact-btn" @click="openFactComposer()">
            <Plus :size="13" />
            Remember Fact
          </BaseButton>
        </div>
      </header>

      <!-- Mode 0: Vault Overview Landing Page -->
      <div v-if="centerMode === 'overview'" class="center-body overview-pane">
        <form class="vault-search ov-search" @submit.prevent="runSearch">
          <Search :size="14" class="muted" />
          <input
            v-model="searchQuery"
            type="text"
            class="vault-search-input"
            placeholder="Search across entities, facts, and notes..."
            data-testid="vault-search-input"
          />
          <button
            v-if="searchQuery"
            type="button"
            class="icon-btn"
            aria-label="Clear search"
            @click="clearSearch"
          >
            <X :size="13" />
          </button>
        </form>

        <div v-if="hasSearched" class="ov-section">
          <div class="section-head">
            <span>Search Results ({{ searchResults.length }})</span>
            <button type="button" class="link-btn" @click="clearSearch">Clear</button>
          </div>
          <div v-if="searching" class="muted empty-hint">Searching hybrid index…</div>
          <div v-else-if="searchResults.length === 0" class="muted empty-hint">No matching memories found.</div>
          <div v-else class="ov-hits">
            <div v-for="(hit, idx) in searchResults" :key="hit.id ?? idx" class="search-hit">
              <div class="row-between">
                <BaseBadge :tone="hit.conflict ? 'approval' : 'online'">Tier {{ hit.source_tier ?? 2 }}</BaseBadge>
                <span v-if="hit.score !== undefined" class="mono muted score-txt">{{ hit.score.toFixed(2) }}</span>
              </div>
              <p class="hit-text">{{ hit.statement || hit.text }}</p>
            </div>
          </div>
        </div>

        <div class="ov-kpis">
          <div class="ov-kpi" @click="openGraphForType('ALL')">
            <span class="ov-kpi-lbl">Entities</span>
            <span class="ov-kpi-val mono">{{ entities.length }}</span>
          </div>
          <div class="ov-kpi" @click="centerMode = 'facts'">
            <span class="ov-kpi-lbl">Active Facts</span>
            <span class="ov-kpi-val mono">{{ activeFactCount }}</span>
          </div>
          <div class="ov-kpi" @click="openGraphForType('ALL')">
            <span class="ov-kpi-lbl">Relationships</span>
            <span class="ov-kpi-val mono">{{ edges.length }}</span>
          </div>
          <div class="ov-kpi" @click="centerMode = 'note'">
            <span class="ov-kpi-lbl">Notes</span>
            <span class="ov-kpi-val mono">{{ documents.length }}</span>
          </div>
          <div v-if="auth.isOwner" class="ov-kpi" @click="centerMode = 'vectors'; loadVectors()">
            <span class="ov-kpi-lbl">Vectors</span>
            <span class="ov-kpi-val mono">{{ vectorOverview?.total_vectors ?? 0 }}</span>
          </div>
        </div>

        <div v-if="entityTypeSummary.length" class="ov-section">
          <div class="section-head">
            <span>Entity Types ({{ entityTypeSummary.length }})</span>
            <button type="button" class="link-btn" @click="openGraphForType('ALL')">Open full graph</button>
          </div>
          <div class="ov-type-grid">
            <button
              v-for="tc in entityTypeSummary"
              :key="tc.type"
              type="button"
              class="ov-type-card"
              @click="openGraphForType(tc.type)"
            >
              <span class="entity-type-dot" :style="{ background: tc.color }" />
              <span class="ov-type-name">{{ tc.type }}</span>
              <span class="mono muted">{{ tc.count }}</span>
            </button>
          </div>
        </div>

        <div class="ov-two-col">
          <div class="ov-card">
            <div class="section-head">
              <span>Recent Entities ({{ entities.length }})</span>
              <button type="button" class="link-btn" @click="openFactComposer()">
                <Plus :size="12" /> Add Fact
              </button>
            </div>
            <div v-if="entities.length === 0" class="muted empty-hint">No entities recorded yet.</div>
            <div v-else class="ov-list">
              <button
                v-for="ent in entities.slice(0, 24)"
                :key="ent.id"
                type="button"
                class="tree-item"
                :class="{ active: selectedEntityId === ent.id }"
                @click="selectEntity(ent)"
              >
                <span
                  class="entity-type-dot"
                  :style="{ background: entityTypeColor(ent.entity_type) }"
                />
                <div class="tree-meta">
                  <span class="tree-title">{{ ent.label }}</span>
                  <span class="tree-sub">
                    {{ ent.entity_type }} · {{ ent.active_fact_count }} facts
                  </span>
                </div>
              </button>
            </div>
          </div>

          <div class="ov-card">
            <div class="section-head">
              <span>Markdown Notes ({{ documents.length }})</span>
              <button type="button" class="link-btn" data-testid="new-note-btn" @click="startNewNote">
                <Plus :size="12" /> New Note
              </button>
            </div>
            <div v-if="documents.length === 0" class="muted empty-hint">No Markdown notes yet.</div>
            <div v-else class="ov-list">
              <button
                v-for="doc in documents"
                :key="doc.doc_id"
                type="button"
                class="tree-item"
                @click="openDocument(doc.rel_path)"
              >
                <FileText :size="13" class="tree-icon" />
                <div class="tree-meta">
                  <span class="tree-title">
                    {{ doc.title }}
                    <BaseBadge v-if="docOwnerLabel(doc)" tone="neutral" style="margin-left: 6px">
                      Bot: {{ docOwnerLabel(doc) }}
                    </BaseBadge>
                  </span>
                  <span class="mono tree-sub">{{ doc.rel_path }}</span>
                </div>
              </button>
            </div>
          </div>
        </div>
      </div>

      <!-- Mode 1: Interactive Knowledge Graph -->
      <div v-else-if="centerMode === 'graph'" class="center-body">
        <KnowledgeGraphExplorer
          :selected-entity-id="selectedEntityId"
          :focused-entity-id="focusedEntityId"
          :initial-type-filter="graphTypeFilter"
          :refresh-tick="graphRefreshTick"
          @select-entity="selectEntity"
          @clear-focus="focusedEntityId = null"
          @snapshot-loaded="onSnapshotLoaded"
        />
      </div>

      <!-- Mode 2: Markdown Note Editor with Notes Index Sidebar -->
      <div v-else-if="centerMode === 'note'" class="center-body note-layout">
        <aside class="notes-index" aria-label="Notes index">
          <div class="notes-index-head">
            <span class="notes-index-title">Notes ({{ documents.length }})</span>
            <button type="button" class="link-btn" @click="startNewNote">
              <Plus :size="12" /> New
            </button>
          </div>
          <div class="notes-index-scroll">
            <div class="notes-index-group">
              <div class="notes-index-label">Household ({{ householdDocuments.length }})</div>
              <div v-if="householdDocuments.length === 0" class="muted notes-index-empty">
                No household notes yet.
              </div>
              <button
                v-for="doc in householdDocuments"
                :key="doc.doc_id"
                type="button"
                class="notes-index-item"
                :class="{ active: doc.rel_path === noteRelPath }"
                @click="openDocument(doc.rel_path)"
              >
                <FileText :size="12" class="tree-icon" />
                <div class="tree-meta">
                  <span class="tree-title">{{ doc.title }}</span>
                  <span class="mono tree-sub">{{ doc.rel_path }}</span>
                </div>
              </button>
            </div>

            <div class="notes-index-group">
              <div class="notes-index-label">Bot Notes ({{ botDocuments.length }})</div>
              <div v-if="botDocuments.length === 0" class="muted notes-index-empty">
                No bot notes yet.
              </div>
              <button
                v-for="doc in botDocuments"
                :key="doc.doc_id"
                type="button"
                class="notes-index-item"
                :class="{ active: doc.rel_path === noteRelPath }"
                @click="openDocument(doc.rel_path)"
              >
                <FileText :size="12" class="tree-icon" />
                <div class="tree-meta">
                  <span class="tree-title">{{ docOwnerLabel(doc) || doc.title }}</span>
                  <span class="mono tree-sub">{{ doc.rel_path }}</span>
                </div>
              </button>
            </div>
          </div>
        </aside>

        <div class="note-editor-col">
          <div class="note-header">
            <BaseInput v-model="noteTitle" label="Title" style="flex: 1" />
            <BaseInput v-model="noteRelPath" label="Vault Path" monospace style="flex: 1" />
          </div>
          <MarkdownViewer
            v-model:content="noteBody"
            editable
            :if-match-hash="noteHash"
            :conflict-banner="conflictBanner"
            @reload-disk="openDocument(noteRelPath)"
          />
          <div class="row-between">
            <BaseButton
              v-if="noteDocId"
              variant="danger"
              size="sm"
              @click="forgetCurrentNote"
            >
              <Trash2 :size="13" />
              Forget Note
            </BaseButton>
            <span v-else class="mono muted">New unsaved note</span>
            <BaseButton variant="primary" size="sm" :loading="savingNote" @click="saveNote">
              <Save :size="13" />
              Save Note
            </BaseButton>
          </div>
        </div>
      </div>

      <!-- Mode 3: Facts Ledger + Remember Fact Composer -->
      <div v-else-if="centerMode === 'facts'" class="center-body facts-pane">
        <div v-if="showFactForm" class="fact-composer">
          <div class="row-between">
            <strong>Remember Durable Fact</strong>
            <button type="button" class="icon-btn" @click="showFactForm = false">
              <X :size="14" />
            </button>
          </div>
          <div class="grid-2">
            <BaseInput v-model="factSubject" label="Subject Entity ID" placeholder="owner / ent_alice" monospace />
            <label class="select-field">
              <span>Predicate</span>
              <select v-model="factPredicate" class="native-select mono">
                <option v-for="p in BASELINE_PREDICATES" :key="p" :value="p">{{ p }}</option>
              </select>
            </label>
          </div>
          <div class="grid-2">
            <BaseInput v-model="factObject" label="Target Entity (optional link)" placeholder="pune / alberto_v2" monospace />
            <BaseInput v-model="factStatement" label="Statement" placeholder="Owner lives in Pune" />
          </div>
          <div class="row">
            <BaseButton variant="primary" size="sm" :loading="savingFact" @click="saveFact">
              Save Fact
            </BaseButton>
            <BaseButton variant="ghost" size="sm" @click="showFactForm = false">Cancel</BaseButton>
          </div>
        </div>

        <div class="row-between">
          <div class="row">
            <button
              v-for="f in (['all', 'active', 'historical'] as const)"
              :key="f"
              type="button"
              class="filter-pill"
              :class="{ active: factFilter === f }"
              @click="factFilter = f"
            >
              {{ f }} ({{
                f === 'all'
                  ? entityScopedFacts.length
                  : f === 'active'
                    ? entityActiveFactCount
                    : entityHistoricalFactCount
              }})
            </button>
          </div>
          <span v-if="selectedEntity" class="mono muted">
            Showing {{ ledgerFacts.length }} of {{ facts.length }} ({{ selectedEntity.label }})
            <button type="button" class="link-btn" @click="selectedEntityId = null">Show all</button>
          </span>
        </div>

        <div v-if="ledgerFacts.length === 0" class="muted empty-hint">
          No facts match this filter. Click "Remember Fact" to add one.
        </div>
        <div v-else class="facts-list">
          <div
            v-for="fact in ledgerFacts"
            :key="fact.id"
            class="fact-row"
            :class="{ historical: !fact.active_at_as_of }"
          >
            <div class="row-between">
              <div class="row">
                <BaseBadge :tone="fact.active_at_as_of ? 'online' : 'offline'">
                  {{ fact.active_at_as_of ? 'Active' : fact.status }}
                </BaseBadge>
                <BaseBadge tone="neutral">Tier {{ fact.source_tier }}</BaseBadge>
                <span class="pred-chip">{{ entityLabel(fact.subject_id) }} · {{ fact.predicate }}</span>
              </div>
              <div class="row" style="gap: 4px">
                <button
                  v-if="fact.user_locked"
                  type="button"
                  class="icon-btn"
                  title="User-locked (protected from Harvest). Click to unlock."
                  @click="releaseLock('fact', fact.id)"
                >
                  <Lock :size="13" />
                </button>
                <button
                  type="button"
                  class="icon-btn danger-hover"
                  title="Forget (tombstone) fact"
                  @click="forgetFact(fact.id)"
                >
                  <Trash2 :size="13" />
                </button>
              </div>
            </div>
            <p class="fact-stmt">{{ cleanStatement(fact.statement) }}</p>
            <div class="mono muted fact-dates">
              rec: {{ fact.recorded_at.slice(0, 19) }}
              <span v-if="fact.superseded_at"> · sup: {{ fact.superseded_at.slice(0, 19) }}</span>
            </div>
          </div>
        </div>
      </div>

      <!-- Mode 4: Embeddings & Vector Index Linking -->
      <div v-else class="center-body facts-pane">
        <div class="vec-meta-bar">
          <div class="row" style="flex-wrap: wrap">
            <BaseBadge tone="online">{{ vectorOverview?.model_name ?? 'BAAI/bge-m3' }}</BaseBadge>
            <BaseBadge tone="neutral">{{ vectorOverview?.dimensions ?? 1024 }}d target</BaseBadge>
            <BaseBadge tone="neutral">{{ vectorOverview?.active_collection ?? 'mem_gen_default' }}</BaseBadge>
            <span class="mono muted pred-chip">
              facts: {{ vectorOverview?.by_kind?.fact ?? 0 }} · notes: {{ vectorOverview?.by_kind?.markdown ?? 0 }}
            </span>
          </div>
          <BaseButton size="sm" variant="secondary" :loading="rebuildingVectors" @click="rebuildVectors">
            <RefreshCw :size="13" />
            Rebuild
          </BaseButton>
        </div>

        <div v-if="!vectorOverview || vectorOverview.entries.length === 0" class="muted empty-hint">
          No derived vectors indexed yet. Click Rebuild or remember a fact to index vectors.
        </div>
        <div v-else class="facts-list">
          <div v-for="entry in vectorOverview.entries" :key="entry.vec_id" class="fact-row">
            <div class="row-between">
              <div class="row">
                <BaseBadge :tone="entry.source_kind === 'fact' ? 'online' : 'working'">
                  {{ entry.source_kind }}
                </BaseBadge>
                <BaseBadge :tone="entry.dims === vectorOverview.dimensions ? 'neutral' : 'approval'">
                  {{ entry.dims }}d{{ entry.dims !== vectorOverview.dimensions ? ' (fallback)' : '' }}
                </BaseBadge>
                <span class="mono muted pred-chip">{{ entry.vec_id }}</span>
              </div>
              <button
                type="button"
                class="link-btn"
                title="Jump to linked Graph Entity or Markdown Note"
                @click="jumpToVectorSource(entry)"
              >
                <Link2 :size="12" />
                {{
                  entry.metadata?.subject_id
                    ? entityLabel(String(entry.metadata.subject_id))
                    : entry.metadata?.rel_path || entry.source_id
                }}
              </button>
            </div>
            <p class="fact-stmt">{{ entry.document_text }}</p>
            <div class="mono muted fact-dates">
              scope: {{ entry.scope_key }} · source: {{ entry.source_id }}
            </div>
          </div>
        </div>
      </div>
    </section>

    <div
      v-if="selectedEntity"
      class="splitter"
      role="separator"
      aria-orientation="vertical"
      aria-label="Resize center pane and inspector"
      title="Drag to resize · Double-click to reset"
      @mousedown="startResize('right')"
      @dblclick="resetPaneWidth('right')"
    >
      <div class="drag-grip" />
    </div>

    <!-- RIGHT PANE: Entity Inspector (opens on click) -->
    <aside v-if="selectedEntity" class="vault-inspector" aria-label="Memory inspector">
        <div class="inspector-head">
          <div>
            <strong :title="selectedEntity.id">{{ selectedEntity.label }}</strong>
            <div class="insp-type-line">
              <span
                class="entity-type-dot"
                :style="{ background: entityTypeColor(selectedEntity.entity_type) }"
              />
              <span class="insp-type-label">{{ selectedEntity.entity_type }}</span>
              <span class="muted">· {{ selectedEntity.active_fact_count }} active facts</span>
            </div>
          </div>
          <button type="button" class="icon-btn" aria-label="Close entity" @click="selectedEntityId = null">
            <X :size="14" />
          </button>
        </div>

        <p v-if="selectedEntity.summary" class="muted insp-summary">{{ selectedEntity.summary }}</p>

        <div class="row">
          <BaseButton size="sm" variant="secondary" @click="focusSelectedEntity">
            <Focus :size="13" />
            1-Hop Graph
          </BaseButton>
          <BaseButton size="sm" variant="ghost" @click="openFactComposer(selectedEntity.id)">
            <Plus :size="13" />
            Add Fact
          </BaseButton>
        </div>

        <div class="insp-tabs" role="tablist">
          <button
            type="button"
            role="tab"
            class="insp-tab"
            :class="{ active: inspectorTab === 'props' }"
            @click="inspectorTab = 'props'"
          >
            Properties ({{ selectedEntityPropSummary.filled }}/{{ selectedEntityPropSummary.total }})
          </button>
          <button
            type="button"
            role="tab"
            class="insp-tab"
            :class="{ active: inspectorTab === 'facts' }"
            @click="inspectorTab = 'facts'"
          >
            Facts ({{ inspectorFacts.length }})
          </button>
          <button
            type="button"
            role="tab"
            class="insp-tab"
            :class="{ active: inspectorTab === 'timeline' }"
            @click="inspectorTab = 'timeline'"
          >
            Timeline ({{ inspectorTimelineFacts.length }})
          </button>
        </div>

        <EntityPropertyEditor
          v-if="inspectorTab === 'props'"
          :entity="selectedEntity"
          :schema-fields="selectedEntitySchemaFields"
          @updated="onEntityPropertiesUpdated"
          @release-lock="(field) => releaseLock('entity', selectedEntity!.id, field)"
        />

        <div v-else-if="inspectorTab === 'facts'" class="inspector-scroll">
          <div v-if="inspectorFacts.length === 0" class="muted empty-hint">No active facts for this entity.</div>
          <div
            v-for="fact in inspectorFacts"
            :key="fact.id"
            class="fact-row"
          >
            <div class="row-between">
              <BaseBadge tone="online">
                {{ fact.predicate }}
              </BaseBadge>
              <div class="row" style="gap: 4px">
                <button
                  v-if="fact.user_locked"
                  type="button"
                  class="icon-btn"
                  title="User-locked (protected from Harvest). Click to unlock."
                  @click="releaseLock('fact', fact.id)"
                >
                  <Lock :size="12" />
                </button>
                <button
                  type="button"
                  class="icon-btn danger-hover"
                  title="Forget fact"
                  @click="forgetFact(fact.id)"
                >
                  <Trash2 :size="12" />
                </button>
              </div>
            </div>
            <p class="fact-stmt">{{ cleanStatement(fact.statement) }}</p>
          </div>
        </div>

        <div v-else class="inspector-scroll">
          <div v-if="inspectorTimelineFacts.length === 0" class="muted empty-hint">No history for this entity.</div>
          <div
            v-for="fact in inspectorTimelineFacts"
            :key="fact.id"
            class="fact-row"
            :class="{ historical: !fact.active_at_as_of }"
          >
            <div class="row-between">
              <BaseBadge :tone="fact.active_at_as_of ? 'online' : 'offline'">
                {{ fact.predicate }}
              </BaseBadge>
              <span class="mono muted" style="font-size: 10px">
                {{ fact.active_at_as_of ? 'active' : fact.status }}
              </span>
            </div>
            <p class="fact-stmt">{{ cleanStatement(fact.statement) }}</p>
            <div class="mono muted fact-dates">
              {{ fact.recorded_at.slice(0, 19).replace('T', ' ') }}
              <span v-if="fact.superseded_at"> · sup {{ fact.superseded_at.slice(0, 10) }}</span>
            </div>
          </div>
        </div>
    </aside>

    <!-- Opt-In Deep Knowledge Synthesis Modal (P4-M4-02) -->
    <BaseModal
      :open="showSynthesisModal"
      title="Deep Knowledge Synthesis"
      @close="showSynthesisModal = false"
    >
      <div class="synth-body">
        <p class="muted synth-desc">
          Runs an opt-in multi-step research compaction over your Graph facts, Markdown notes, and
          Vectors inside an ephemeral StateBackend scratchpad (zero host disk writes).
        </p>
        <BaseInput
          v-model="synthTopic"
          label="Research Topic / Question"
          placeholder="e.g. Compact Q1 launch decisions, timeline changes, and open conflicts"
          data-testid="synth-topic-input"
        />
        <div class="synth-opts">
          <label class="synth-check">
            <input v-model="synthIncludeHistorical" type="checkbox" />
            <span>Include historical &amp; superseded facts</span>
          </label>
          <label class="synth-check">
            <input v-model="synthSaveNote" type="checkbox" data-testid="synth-save-checkbox" />
            <span>Save compacted synthesis as Markdown note in Vault</span>
          </label>
        </div>
        <BaseInput
          v-if="synthSaveNote"
          v-model="synthSavePath"
          label="Optional Vault Path"
          placeholder="synthesis/my-topic.md (auto-generated if blank)"
          monospace
        />
        <div v-if="synthesisResult" class="synth-result" data-testid="synth-result">
          <div class="row-between">
            <div class="row">
              <BaseBadge tone="online">{{ synthesisResult.backend }} backend</BaseBadge>
              <BaseBadge tone="neutral">{{ synthesisResult.sources_consulted.length }} sources</BaseBadge>
              <span class="mono muted score-txt">{{ synthesisResult.duration_ms }} ms</span>
            </div>
            <button
              v-if="synthesisResult.saved_rel_path"
              type="button"
              class="link-btn"
              @click="openSynthesizedNote"
            >
              Open Note
            </button>
          </div>
          <pre class="synth-output">{{ synthesisResult.summary }}</pre>
        </div>
      </div>
      <template #footer>
        <BaseButton variant="ghost" size="sm" @click="showSynthesisModal = false">Close</BaseButton>
        <BaseButton
          variant="primary"
          size="sm"
          :loading="synthesizing"
          :disabled="!synthTopic.trim()"
          data-testid="run-synthesis-btn"
          @click="runDeepSynthesis"
        >
          <Sparkles :size="13" />
          Run Synthesis
        </BaseButton>
      </template>
    </BaseModal>
  </div>
</template>

<style scoped>
.vault-workspace {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 0;
  flex: 1;
  height: 100%;
  min-height: 520px;
}
.vault-workspace.has-inspector {
  grid-template-columns: minmax(0, 1fr) 10px var(--mem-right-w, 300px);
}
.overview-pane {
  display: flex;
  flex-direction: column;
  gap: 14px;
  overflow-y: auto;
  padding-right: 2px;
}
.ov-search {
  max-width: 480px;
}
.ov-kpis {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(130px, 1fr));
  gap: 10px;
}
.ov-kpi {
  padding: 12px 14px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg-elevated);
  display: flex;
  flex-direction: column;
  gap: 4px;
  cursor: pointer;
}
.ov-kpi:hover {
  border-color: var(--border-strong);
}
.ov-kpi-lbl {
  font-size: 11px;
  color: var(--text-secondary);
}
.ov-kpi-val {
  font-size: 20px;
  font-weight: 700;
}
.ov-section {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.ov-type-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: 8px;
}
.ov-type-card {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg-elevated);
  color: var(--text-primary);
  font-size: 12px;
  cursor: pointer;
  text-align: left;
}
.ov-type-card:hover {
  border-color: var(--accent-primary);
}
.ov-type-name {
  flex: 1;
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ov-two-col {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
  gap: 12px;
  min-height: 0;
}
.ov-card {
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg-elevated);
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.ov-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
  max-height: 360px;
  overflow-y: auto;
}
.note-select {
  flex: 1;
  max-width: 380px;
  padding: 5px 8px;
  font-size: 12px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--bg-canvas);
  color: var(--text-primary);
}
.ov-hits {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 8px;
}
.vault-workspace.dragging {
  user-select: none;
  cursor: col-resize;
}
.splitter {
  width: 10px;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: col-resize;
}
.drag-grip {
  width: 3px;
  height: 44px;
  border-radius: var(--radius-sm);
  background: var(--border-subtle);
  transition: background var(--transition-fast), height var(--transition-fast);
}
.splitter:hover .drag-grip,
.vault-workspace.dragging .drag-grip {
  background: var(--accent-primary);
  height: 68px;
}
@media (max-width: 1120px) {
  .vault-workspace {
    grid-template-columns: 220px 1fr;
    gap: var(--space-2);
    height: auto;
  }
  .splitter {
    display: none;
  }
  .vault-inspector {
    grid-column: 1 / -1;
  }
}
@media (max-width: 760px) {
  .vault-workspace {
    grid-template-columns: 1fr;
  }
}

.vault-sidebar,
.vault-center,
.vault-inspector {
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  display: flex;
  flex-direction: column;
  min-height: 0;
  overflow: hidden;
}
.vault-sidebar,
.vault-inspector {
  padding: var(--space-3);
  gap: var(--space-3);
}
.vault-center {
  padding: var(--space-3);
  gap: var(--space-2);
}

.vault-search {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 5px 8px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  background: var(--bg-canvas);
  transition: border-color var(--transition-fast);
}
.vault-search:focus-within {
  border-color: var(--accent-primary);
}
.vault-search-input {
  border: none;
  outline: none;
  background: transparent;
  color: var(--text-primary);
  font-size: var(--text-sm);
  flex: 1;
  min-width: 0;
}

.vault-scroll,
.inspector-scroll {
  flex: 1;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
  min-height: 0;
}
.vault-section {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 11px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: var(--text-secondary);
}

.tree-item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 6px 8px;
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-primary);
  text-align: left;
  cursor: pointer;
  width: 100%;
}
.tree-item:hover {
  background: var(--bg-elevated);
}
.tree-item.active {
  background: var(--accent-soft);
  border-color: color-mix(in srgb, var(--accent-primary) 35%, transparent);
}
.tree-icon {
  margin-top: 2px;
  color: var(--text-secondary);
  flex-shrink: 0;
}
.tree-meta {
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.tree-title {
  font-size: var(--text-sm);
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tree-sub {
  font-size: 11px;
  color: var(--text-secondary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.center-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-2);
  padding-bottom: var(--space-2);
  border-bottom: 1px solid var(--border-subtle);
}
.mode-tabs {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 3px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
}
.mode-tab {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-secondary);
  font-size: var(--text-xs);
  font-weight: 500;
  cursor: pointer;
  transition: background var(--transition-fast), color var(--transition-fast);
}
.mode-tab:hover {
  color: var(--text-primary);
}
.mode-tab.active {
  background: var(--bg-surface);
  color: var(--text-primary);
  box-shadow: var(--highlight-top), var(--shadow-sm);
}

.center-body {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: auto;
}
.note-pane,
.facts-pane {
  gap: var(--space-3);
}
.note-layout {
  display: flex;
  flex-direction: row;
  gap: var(--space-3);
  min-height: 0;
  height: 100%;
}
.notes-index {
  width: 220px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
  overflow: hidden;
}
.notes-index-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 10px;
  border-bottom: 1px solid var(--border-subtle);
}
.notes-index-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--text-primary);
}
.notes-index-scroll {
  flex: 1;
  overflow-y: auto;
  padding: 6px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.notes-index-group {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.notes-index-label {
  font-size: 10px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--text-muted);
  padding: 2px 6px 4px;
}
.notes-index-empty {
  font-size: 11px;
  padding: 2px 6px;
}
.notes-index-item {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  width: 100%;
  padding: 6px 8px;
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  background: transparent;
  text-align: left;
  cursor: pointer;
  color: var(--text-primary);
}
.notes-index-item:hover {
  background: var(--bg-hover, rgba(128, 128, 128, 0.08));
}
.notes-index-item.active {
  background: var(--bg-canvas);
  border-color: var(--accent-primary);
}
.note-editor-col {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}
.note-header {
  display: flex;
  gap: var(--space-3);
}

.fact-composer {
  padding: var(--space-3);
  border: 1px solid var(--accent-primary);
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
.select-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: var(--text-xs);
  color: var(--text-secondary);
}
.native-select {
  height: 32px;
  padding: 0 28px 0 8px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  background-color: var(--bg-canvas);
  color: var(--text-primary);
  font-size: var(--text-xs);
}

.filter-pill {
  padding: 3px 9px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  background: var(--bg-canvas);
  color: var(--text-secondary);
  font-size: var(--text-xs);
  text-transform: capitalize;
  cursor: pointer;
}
.filter-pill.active {
  border-color: var(--accent-primary);
  color: var(--accent-primary);
  background: var(--bg-elevated);
}

.facts-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
.vec-meta-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  padding: var(--space-2);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
}
.fact-row,
.search-hit {
  flex-shrink: 0;
  padding: var(--space-2);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.fact-row.historical {
  opacity: 0.65;
  border-style: dashed;
}
.fact-stmt,
.hit-text {
  margin: 0;
  font-size: var(--text-sm);
  line-height: 1.35;
}
.fact-dates,
.pred-chip,
.score-txt {
  font-size: 11px;
}

.inspector-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-2);
}
.insp-sub {
  font-size: 11px;
}
.entity-type-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
}
.insp-type-line {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 3px;
  font-size: 11px;
}
.insp-type-label {
  font-weight: 600;
  color: var(--text-primary);
}
.insp-summary {
  margin: 0;
  font-size: var(--text-xs);
}
.insp-props {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--border-subtle);
}
.insp-tabs {
  display: flex;
  gap: 4px;
  border-bottom: 1px solid var(--border-subtle);
  padding-bottom: 6px;
}
.insp-tab {
  flex: 1;
  padding: 5px 8px;
  font-size: 11px;
  font-weight: 600;
  border-radius: var(--radius-sm);
  border: 1px solid transparent;
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
}
.insp-tab.active {
  background: var(--bg-elevated);
  border-color: var(--border-subtle);
  color: var(--text-primary);
}
.prop-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  font-size: 11px;
  padding: 2px 0;
}
.prop-key {
  flex-shrink: 0;
}
.prop-val {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  text-align: right;
  word-break: break-word;
}
.stat-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: var(--space-2);
}
.stat-tile {
  padding: var(--space-2);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
  display: flex;
  flex-direction: column;
}
.stat-val {
  font-size: var(--text-lg);
  font-weight: 700;
}
.stat-lbl {
  font-size: 11px;
  color: var(--text-secondary);
}
.inspector-footer {
  padding-top: var(--space-2);
  border-top: 1px solid var(--border-subtle);
}

.icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 4px;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
}
.icon-btn:hover {
  background: var(--bg-elevated);
  color: var(--text-primary);
}
.icon-btn.danger-hover:hover {
  color: var(--status-danger);
}
.link-btn {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  border: none;
  background: transparent;
  color: var(--accent-primary);
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
  padding: 0;
}
.empty-hint {
  font-size: var(--text-xs);
  padding: 4px 2px;
}
.synth-body {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}
.synth-desc {
  font-size: var(--text-xs);
  line-height: 1.45;
  margin: 0;
}
.synth-opts {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.synth-check {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--text-xs);
  color: var(--text-primary);
  cursor: pointer;
}
.synth-result {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-2);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  background: var(--bg-canvas);
}
.synth-output {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: var(--font-sans);
  font-size: var(--text-xs);
  line-height: 1.5;
  color: var(--text-primary);
  max-height: 260px;
  overflow-y: auto;
}
</style>
