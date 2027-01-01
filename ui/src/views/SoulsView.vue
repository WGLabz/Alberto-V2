<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue';
import { useRoute } from 'vue-router';
import {
  Cpu,
  GitCompare,
  History,
  Map as MapIcon,
  MessageSquare,
  Pencil,
  Redo2,
  RefreshCw,
  RotateCcw,
  Save,
  Search,
  Send,
  Sliders,
  Sparkles,
  Undo2,
  Check,
  X,
} from 'lucide-vue-next';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import BaseCard from '@/components/base/BaseCard.vue';
import BaseModal from '@/components/base/BaseModal.vue';
import LearningPanel from '@/components/learning/LearningPanel.vue';
import { useApi } from '@/composables/useApi';
import { useUiStore } from '@/stores/ui';

interface SoulItem {
  id: string;
  name: string;
  group: 'master' | 'town_planner' | 'bots' | 'minions' | 'scouts' | 'people';
  kind: string;
  is_person: boolean;
  is_oob?: boolean;
  summary: string;
  prompt_md?: string;
  skills_md?: string;
  content: string;
  llm_endpoint_id?: string | null;
  model_name?: string | null;
  lifecycle_status?: string;
  template_provider_id?: string | null;
  template_update_available?: boolean;
  template_updated_files?: string[];
  traits?: {
    archetype?: string;
    accent_color?: string;
    chronotype?: string;
    favorite_venues?: string[];
  } | null;
}

interface TownPlace {
  id: string;
  name: string;
  district: string;
  vibe: string;
  visit_allowed: boolean;
  description: string;
}

interface ChatMsg {
  role: 'user' | 'assistant';
  content: string;
  suggested_content?: string | null;
}

const route = useRoute();
const { request } = useApi();
const ui = useUiStore();
const learningOpen = ref(false);

interface EndpointOption {
  id: string;
  display_name: string;
  default_model?: string;
  enabled: boolean;
}

interface SoulDirectorState {
  mode: 'off' | 'events_only' | 'live';
  llm_endpoint_id?: string | null;
  model_name?: string | null;
  interval_sec?: number;
  last_tick_at?: string | null;
}

const items = ref<SoulItem[]>([]);
const llmEndpoints = ref<EndpointOption[]>([]);
const loading = ref(true);
const selectedId = ref<string>('');
const searchQuery = ref('');
const categoryFilter = ref<'all' | SoulItem['group']>('all');
const centerTab = ref<'soul' | 'prompt' | 'skills' | 'llm'>('soul');

const draftContent = ref('');
const draftPrompt = ref('');
const draftSkills = ref('');
const draftEndpointId = ref('');
const draftModelName = ref('');
const undoStack = ref<string[]>([]);
const redoStack = ref<string[]>([]);
const showDiff = ref(false);
const saving = ref(false);
const generating = ref(false);
const editingName = ref(false);
const renameDraft = ref('');
const renaming = ref(false);
const renameInputRef = ref<HTMLInputElement | null>(null);

// Soul Director modal
const directorOpen = ref(false);
const directorSaving = ref(false);
const directorState = ref<SoulDirectorState>({
  mode: 'live',
  llm_endpoint_id: '',
  model_name: '',
  interval_sec: 45,
});

interface SoulVersion {
  version_id: string;
  version_num: number;
  created_at: string;
  preview: string;
  content: string;
}

// Town Registry (read-only)
const registryOpen = ref(false);
const townPlaces = ref<TownPlace[]>([]);

// Version History
const historyOpen = ref(false);
const historyLoading = ref(false);
const restoringVersion = ref<string | null>(null);
const versions = ref<SoulVersion[]>([]);

// Exclusive Town Planner Chat
const chatInput = ref('');
const chatSending = ref(false);
const chatMessages = ref<ChatMsg[]>([
  {
    role: 'assistant',
    content:
      "Welcome to the Town Planning Office! Pick any character or household resident on the left, and tell me how you'd like to shape their personality.",
  },
]);

const groupOrder: Array<{ key: SoulItem['group']; label: string }> = [
  { key: 'master', label: 'Master Butler' },
  { key: 'town_planner', label: 'Town Planner' },
  { key: 'bots', label: 'Bots' },
  { key: 'minions', label: 'Minions' },
  { key: 'scouts', label: 'Scouts' },
  { key: 'people', label: 'People (Household)' },
];

const selectedItem = computed(() => items.value.find((i) => i.id === selectedId.value) ?? null);

const groupedItems = computed(() => {
  const q = searchQuery.value.trim().toLowerCase();
  return groupOrder
    .filter((g) => categoryFilter.value === 'all' || g.key === categoryFilter.value)
    .map((g) => ({
      ...g,
      items: items.value.filter((i) => {
        if (i.group !== g.key) return false;
        if (!q) return true;
        return (
          i.name.toLowerCase().includes(q) ||
          i.id.toLowerCase().includes(q) ||
          (i.summary || '').toLowerCase().includes(q)
        );
      }),
    }))
    .filter((g) => g.items.length > 0);
});

interface DiffLine {
  kind: 'same' | 'add' | 'del';
  text: string;
}

function computeLineDiff(beforeText: string, afterText: string): DiffLine[] {
  const a = beforeText.split(/\r?\n/);
  const b = afterText.split(/\r?\n/);
  const m = a.length;
  const n = b.length;
  const dp: number[][] = Array.from({ length: m + 1 }, () => new Array<number>(n + 1).fill(0));
  for (let i = m - 1; i >= 0; i--) {
    for (let j = n - 1; j >= 0; j--) {
      dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }
  const out: DiffLine[] = [];
  let i = 0;
  let j = 0;
  while (i < m && j < n) {
    if (a[i] === b[j]) {
      out.push({ kind: 'same', text: a[i] });
      i++;
      j++;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      out.push({ kind: 'del', text: a[i] });
      i++;
    } else {
      out.push({ kind: 'add', text: b[j] });
      j++;
    }
  }
  while (i < m) out.push({ kind: 'del', text: a[i++] });
  while (j < n) out.push({ kind: 'add', text: b[j++] });
  return out;
}

const hasSoulChanges = computed(() =>
  Boolean(selectedItem.value && draftContent.value !== (selectedItem.value.content || '')),
);
const hasPromptChanges = computed(() =>
  Boolean(selectedItem.value && !selectedItem.value.is_person && draftPrompt.value !== (selectedItem.value.prompt_md || '')),
);
const hasSkillsChanges = computed(() =>
  Boolean(selectedItem.value && !selectedItem.value.is_person && draftSkills.value !== (selectedItem.value.skills_md || '')),
);

const hasChanges = computed(() => {
  const cur = selectedItem.value;
  if (!cur) return false;
  if (centerTab.value === 'prompt' && !cur.is_person) return hasPromptChanges.value;
  if (centerTab.value === 'skills' && !cur.is_person) return hasSkillsChanges.value;
  return hasSoulChanges.value;
});

const diffLines = computed<DiffLine[]>(() => {
  const cur = selectedItem.value;
  if (!cur) return [];
  if (centerTab.value === 'prompt' && !cur.is_person) {
    return computeLineDiff(cur.prompt_md || '', draftPrompt.value);
  }
  if (centerTab.value === 'skills' && !cur.is_person) {
    return computeLineDiff(cur.skills_md || '', draftSkills.value);
  }
  return computeLineDiff(cur.content || '', draftContent.value);
});

const diffStats = computed(() => {
  let added = 0;
  let removed = 0;
  for (const l of diffLines.value) {
    if (l.kind === 'add') added++;
    else if (l.kind === 'del') removed++;
  }
  return { added, removed };
});

function pushDraft(nextVal: string) {
  if (nextVal === draftContent.value) return;
  undoStack.value.push(draftContent.value);
  if (undoStack.value.length > 50) undoStack.value.shift();
  redoStack.value = [];
  draftContent.value = nextVal;
}

function undoDraft() {
  if (undoStack.value.length === 0) return;
  redoStack.value.push(draftContent.value);
  draftContent.value = undoStack.value.pop()!;
}

function redoDraft() {
  if (redoStack.value.length === 0) return;
  undoStack.value.push(draftContent.value);
  draftContent.value = redoStack.value.pop()!;
}

function onEditorKeydown(e: KeyboardEvent) {
  const mod = e.ctrlKey || e.metaKey;
  if (!mod) return;
  const k = e.key.toLowerCase();
  if (k === 'z' && !e.shiftKey) {
    if (undoStack.value.length > 0) {
      e.preventDefault();
      undoDraft();
    }
  } else if (k === 'y' || (k === 'z' && e.shiftKey)) {
    if (redoStack.value.length > 0) {
      e.preventDefault();
      redoDraft();
    }
  }
}

function selectItem(item: SoulItem) {
  selectedId.value = item.id;
  draftContent.value = item.content || '';
  draftPrompt.value = item.prompt_md || '';
  draftSkills.value = item.skills_md || '';
  draftEndpointId.value = item.llm_endpoint_id || '';
  draftModelName.value = item.model_name || '';
  undoStack.value = [];
  redoStack.value = [];
  showDiff.value = false;
  editingName.value = false;
  stagedTemplateFiles.value = new Set();
  if (item.is_person) centerTab.value = 'soul';
}

function startRename() {
  const cur = selectedItem.value;
  if (!cur || cur.is_person || cur.is_oob) return;
  renameDraft.value = cur.name;
  editingName.value = true;
  void nextTick(() => {
    renameInputRef.value?.focus();
    renameInputRef.value?.select();
  });
}

function cancelRename() {
  editingName.value = false;
  renameDraft.value = '';
}

async function saveRename() {
  const cur = selectedItem.value;
  if (!cur || cur.is_person || cur.is_oob || renaming.value) return;
  const clean = renameDraft.value.trim();
  if (!clean) {
    ui.showToast('Agent name cannot be empty', 'info');
    return;
  }
  if (clean === cur.name) {
    editingName.value = false;
    return;
  }
  renaming.value = true;
  try {
    const res = await request<{ agent_id: string; name: string }>(
      `/api/v1/agents/${encodeURIComponent(cur.id)}`,
      {
        method: 'PATCH',
        body: JSON.stringify({ name: clean }),
      },
    );
    cur.name = res.name || clean;
    editingName.value = false;
    ui.showToast(`Renamed agent to "${cur.name}"`, 'success');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    renaming.value = false;
  }
}

async function openDirectorModal() {
  directorOpen.value = true;
  try {
    const res = await request<SoulDirectorState>('/api/v1/village/soul-director');
    directorState.value = {
      mode: res.mode ?? 'live',
      llm_endpoint_id: res.llm_endpoint_id ?? '',
      model_name: res.model_name ?? '',
      interval_sec: res.interval_sec ?? 45,
      last_tick_at: res.last_tick_at ?? null,
    };
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function saveDirectorConfig() {
  directorSaving.value = true;
  try {
    await request('/api/v1/village/soul-director', {
      method: 'PUT',
      body: JSON.stringify({
        mode: directorState.value.mode,
        llm_endpoint_id: directorState.value.llm_endpoint_id || null,
        model_name: directorState.value.model_name?.trim() || null,
        interval_sec: Number(directorState.value.interval_sec) || 45,
      }),
    });
    directorOpen.value = false;
    ui.showToast('Soul Director settings updated', 'success');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    directorSaving.value = false;
  }
}

interface TemplatePreviewData {
  provider_id: string;
  updated_files: string[];
  current: Record<string, string>;
  template: Record<string, string>;
}

const loadingTemplatePreview = ref(false);
const stagedTemplateFiles = ref<Set<string>>(new Set());

async function loadTemplateIntoEditor() {
  const cur = selectedItem.value;
  if (!cur || cur.is_person) return;
  loadingTemplatePreview.value = true;
  try {
    const res = await request<TemplatePreviewData>(
      `/api/v1/souls/${encodeURIComponent(cur.id)}/template-preview`,
    );
    const files = res.updated_files.length > 0 ? res.updated_files : Object.keys(res.template);
    const staged = new Set(stagedTemplateFiles.value);
    for (const fname of files) {
      const nextText = res.template[fname];
      if (typeof nextText !== 'string') continue;
      if (fname === 'soul.md') {
        pushDraft(nextText);
      } else if (fname === 'prompt.md') {
        draftPrompt.value = nextText;
      } else if (fname === 'skills.md') {
        draftSkills.value = nextText;
      }
      staged.add(fname);
    }
    stagedTemplateFiles.value = staged;
    const currentFile =
      centerTab.value === 'prompt'
        ? 'prompt.md'
        : centerTab.value === 'skills'
          ? 'skills.md'
          : 'soul.md';
    if (!files.includes(currentFile)) {
      const first = files[0];
      if (first === 'prompt.md') centerTab.value = 'prompt';
      else if (first === 'skills.md') centerTab.value = 'skills';
      else if (first === 'soul.md') centerTab.value = 'soul';
    }
    showDiff.value = true;
    ui.showToast(
      `Loaded ${files.join(', ')} into editor — review diff & click Save to apply`,
      'info',
    );
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    loadingTemplatePreview.value = false;
  }
}

async function savePromptOrSkills() {
  const cur = selectedItem.value;
  if (!cur || cur.is_person) return;
  saving.value = true;
  try {
    const stagedPromptOrSkills = ['prompt.md', 'skills.md'].filter((f) =>
      stagedTemplateFiles.value.has(f),
    );
    if (stagedPromptOrSkills.length > 0 && cur.template_provider_id) {
      const res = await request<{
        applied_files: string[];
        prompt_md: string;
        skills_md: string;
        template_update_available?: boolean;
        template_updated_files?: string[];
      }>(`/api/v1/souls/${encodeURIComponent(cur.id)}/apply-template`, {
        method: 'POST',
        body: JSON.stringify({
          files: stagedPromptOrSkills,
          contents: {
            'prompt.md': draftPrompt.value,
            'skills.md': draftSkills.value,
          },
        }),
      });
      cur.prompt_md = res.prompt_md;
      cur.skills_md = res.skills_md;
      cur.template_update_available = Boolean(res.template_update_available);
      cur.template_updated_files = res.template_updated_files ?? [];
      for (const f of res.applied_files) stagedTemplateFiles.value.delete(f);
      // Also persist the non-staged file if edited
      const otherNeedsSave =
        (!stagedPromptOrSkills.includes('prompt.md') && draftPrompt.value !== (cur.prompt_md || '')) ||
        (!stagedPromptOrSkills.includes('skills.md') && draftSkills.value !== (cur.skills_md || ''));
      if (otherNeedsSave) {
        await request(`/api/v1/agents/${encodeURIComponent(cur.id)}/files`, {
          method: 'PUT',
          body: JSON.stringify({
            prompt_md: draftPrompt.value,
            skills_md: draftSkills.value,
          }),
        });
        cur.prompt_md = draftPrompt.value;
        cur.skills_md = draftSkills.value;
      }
    } else {
      await request(`/api/v1/agents/${encodeURIComponent(cur.id)}/files`, {
        method: 'PUT',
        body: JSON.stringify({
          prompt_md: draftPrompt.value,
          skills_md: draftSkills.value,
        }),
      });
      cur.prompt_md = draftPrompt.value;
      cur.skills_md = draftSkills.value;
    }
    showDiff.value = false;
    ui.showToast(`Saved prompt.md & skills.md for ${cur.name}`, 'success');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    saving.value = false;
  }
}

async function saveLlmConfig() {
  const cur = selectedItem.value;
  if (!cur || cur.is_person) return;
  saving.value = true;
  try {
    await request(`/api/v1/agents/${encodeURIComponent(cur.id)}/runtime`, {
      method: 'PATCH',
      body: JSON.stringify({
        llm_endpoint_id: draftEndpointId.value || null,
        model_name: draftModelName.value.trim() || null,
      }),
    });
    cur.llm_endpoint_id = draftEndpointId.value || null;
    cur.model_name = draftModelName.value.trim() || null;
    ui.showToast(`Updated LLM model for ${cur.name}`, 'success');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    saving.value = false;
  }
}

async function loadSouls() {
  loading.value = true;
  try {
    const [soulsRes, regRes, epsRes] = await Promise.all([
      request<{ items: SoulItem[] }>('/api/v1/souls'),
      request<{ places: TownPlace[] }>('/api/v1/town/registry'),
      request<{ items: EndpointOption[] }>('/api/v1/llm-endpoints'),
    ]);
    items.value = soulsRes.items ?? [];
    townPlaces.value = regRes.places ?? [];
    llmEndpoints.value = (epsRes.items ?? []).filter((e) => e.enabled);

    const qId = typeof route.query.id === 'string' ? route.query.id : '';
    const match = items.value.find((i) => i.id === qId) ?? items.value[0] ?? null;
    if (match) {
      selectItem(match);
    }
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    loading.value = false;
  }
}

watch(
  () => route.query.id,
  (newId) => {
    if (typeof newId === 'string') {
      const found = items.value.find((i) => i.id === newId);
      if (found) selectItem(found);
    }
  },
);

async function saveCurrent() {
  const cur = selectedItem.value;
  if (!cur) return;
  saving.value = true;
  try {
    if (!cur.is_person && stagedTemplateFiles.value.has('soul.md') && cur.template_provider_id) {
      const res = await request<{
        content: string;
        traits?: SoulItem['traits'];
        template_update_available?: boolean;
        template_updated_files?: string[];
      }>(`/api/v1/souls/${encodeURIComponent(cur.id)}/apply-template`, {
        method: 'POST',
        body: JSON.stringify({
          files: ['soul.md'],
          contents: { 'soul.md': draftContent.value },
        }),
      });
      cur.content = res.content;
      if (res.traits) cur.traits = res.traits;
      cur.template_update_available = Boolean(res.template_update_available);
      cur.template_updated_files = res.template_updated_files ?? [];
      stagedTemplateFiles.value.delete('soul.md');
    } else {
      const url = cur.is_person
        ? `/api/v1/souls/person/${encodeURIComponent(cur.id)}`
        : `/api/v1/souls/agent/${encodeURIComponent(cur.id)}`;
      const res = await request<{ content: string; traits?: SoulItem['traits'] }>(url, {
        method: 'PUT',
        body: JSON.stringify({ content: draftContent.value }),
      });
      cur.content = res.content;
      if (res.traits) cur.traits = res.traits;
    }
    showDiff.value = false;
    ui.showToast(`Saved ${cur.is_person ? 'personality.md' : 'soul.md'} for ${cur.name}`, 'success');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    saving.value = false;
  }
}

async function generateWithPlanner() {
  const cur = selectedItem.value;
  if (!cur) return;
  generating.value = true;
  try {
    const res = await request<{ content: string }>('/api/v1/souls/generate', {
      method: 'POST',
      body: JSON.stringify({
        target_name: cur.name,
        target_kind: cur.kind,
        context: cur.summary,
        is_person: cur.is_person,
      }),
    });
    pushDraft(res.content);
    ui.showToast(`Town Planner drafted a new ${cur.is_person ? 'personality.md' : 'soul.md'}`, 'success');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    generating.value = false;
  }
}

async function sendPlannerChat() {
  const text = chatInput.value.trim();
  if (!text || chatSending.value) return;
  chatMessages.value.push({ role: 'user', content: text });
  chatInput.value = '';
  chatSending.value = true;
  try {
    const cur = selectedItem.value;
    const res = await request<{ reply: string; suggested_content?: string | null }>(
      '/api/v1/souls/chat',
      {
        method: 'POST',
        body: JSON.stringify({
          message: text,
          target_id: cur?.id ?? null,
          target_name: cur?.name ?? null,
          target_kind: cur?.kind ?? null,
          current_content: draftContent.value,
          history: chatMessages.value.slice(-8).map((m) => ({
            role: m.role,
            content: m.content,
          })),
        }),
      },
    );
    chatMessages.value.push({
      role: 'assistant',
      content: res.reply,
      suggested_content: res.suggested_content ?? null,
    });
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    chatSending.value = false;
  }
}

async function openVersionHistory() {
  const cur = selectedItem.value;
  if (!cur) return;
  historyOpen.value = true;
  historyLoading.value = true;
  versions.value = [];
  const kind = cur.is_person ? 'person' : 'agent';
  try {
    const res = await request<{ items: SoulVersion[] }>(
      `/api/v1/souls/${kind}/${encodeURIComponent(cur.id)}/versions`,
    );
    versions.value = res.items ?? [];
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    historyLoading.value = false;
  }
}

async function restoreVersion(ver: SoulVersion) {
  const cur = selectedItem.value;
  if (!cur) return;
  restoringVersion.value = ver.version_id;
  const kind = cur.is_person ? 'person' : 'agent';
  try {
    const res = await request<{ content: string; traits?: SoulItem['traits'] }>(
      `/api/v1/souls/${kind}/${encodeURIComponent(cur.id)}/restore/${encodeURIComponent(ver.version_id)}`,
      { method: 'POST' },
    );
    cur.content = res.content;
    draftContent.value = res.content;
    if (res.traits) cur.traits = res.traits;
    historyOpen.value = false;
    ui.showToast(`Restored v${ver.version_num} for ${cur.name}`, 'success');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    restoringVersion.value = null;
  }
}

function applyDraft(content: string) {
  pushDraft(content);
  ui.showToast('Applied Town Planner draft to editor (click Save to persist)', 'info');
}

const ROSTER_W_KEY = 'alberto_souls_roster_w';
const CHAT_W_KEY = 'alberto_souls_chat_w';
const PLANNER_OPEN_KEY = 'alberto_souls_planner_open';
const soulsGridEl = ref<HTMLElement | null>(null);
const plannerOpen = ref<boolean>(localStorage.getItem(PLANNER_OPEN_KEY) === 'true');
const rosterWidth = ref<number>(
  Math.min(340, Math.max(160, Number(localStorage.getItem(ROSTER_W_KEY) || 200))),
);
const chatWidth = ref<number>(
  Math.min(520, Math.max(240, Number(localStorage.getItem(CHAT_W_KEY) || 300))),
);
const draggingPane = ref<'left' | 'right' | null>(null);

function togglePlanner() {
  plannerOpen.value = !plannerOpen.value;
  localStorage.setItem(PLANNER_OPEN_KEY, String(plannerOpen.value));
}

function startResize(which: 'left' | 'right') {
  draggingPane.value = which;
}

function resetPaneWidth(which: 'left' | 'right') {
  if (which === 'left') {
    rosterWidth.value = 200;
    localStorage.setItem(ROSTER_W_KEY, '200');
  } else {
    chatWidth.value = 300;
    localStorage.setItem(CHAT_W_KEY, '300');
  }
}

function onPointerMove(ev: MouseEvent) {
  if (!draggingPane.value || !soulsGridEl.value) return;
  const rect = soulsGridEl.value.getBoundingClientRect();
  const minCenter = 320;
  if (draggingPane.value === 'left') {
    const rightReserve = plannerOpen.value ? chatWidth.value + 10 : 0;
    const maxLeft = Math.min(340, Math.max(160, rect.width - rightReserve - minCenter - 10));
    const next = Math.round(ev.clientX - rect.left);
    rosterWidth.value = Math.min(maxLeft, Math.max(160, next));
  } else {
    const maxRight = Math.min(520, Math.max(240, rect.width - rosterWidth.value - minCenter - 20));
    const next = Math.round(rect.right - ev.clientX);
    chatWidth.value = Math.min(maxRight, Math.max(240, next));
  }
}

function onPointerUp() {
  if (!draggingPane.value) return;
  localStorage.setItem(ROSTER_W_KEY, String(rosterWidth.value));
  localStorage.setItem(CHAT_W_KEY, String(chatWidth.value));
  draggingPane.value = null;
}

onMounted(() => {
  void loadSouls();
  window.addEventListener('mousemove', onPointerMove);
  window.addEventListener('mouseup', onPointerUp);
});

onUnmounted(() => {
  window.removeEventListener('mousemove', onPointerMove);
  window.removeEventListener('mouseup', onPointerUp);
});
</script>

<template>
  <div class="souls-page stack">
    <div class="page-header">
      <div>
        <div class="row">
          <h1 class="page-header-title">Agents &amp; Souls</h1>
          <BaseBadge tone="working">{{ items.length }} Total</BaseBadge>
        </div>
        <p class="page-header-sub">
          Configure <code>soul.md</code>, <code>prompt.md</code>, <code>skills.md</code>, and LLM
          models for all agents &amp; household residents.
        </p>
      </div>
      <div class="row">
        <BaseButton
          size="sm"
          :variant="plannerOpen ? 'primary' : 'secondary'"
          @click="togglePlanner"
        >
          <MessageSquare :size="14" />
          Town Planner
        </BaseButton>
        <BaseButton size="sm" @click="openDirectorModal">
          <Sliders :size="14" />
          Soul Director
        </BaseButton>
        <BaseButton size="sm" @click="learningOpen = true">
          <Sparkles :size="14" />
          Learning
        </BaseButton>
        <BaseButton size="sm" @click="registryOpen = true">
          <MapIcon :size="14" />
          Town Registry ({{ townPlaces.length }})
        </BaseButton>
        <BaseButton size="sm" :loading="loading" @click="loadSouls">
          <RefreshCw :size="14" />
          Refresh
        </BaseButton>
      </div>
    </div>

    <div
      ref="soulsGridEl"
      class="souls-grid"
      :class="{ dragging: Boolean(draggingPane), 'planner-open': plannerOpen }"
      :style="{ '--roster-w': `${rosterWidth}px`, '--chat-w': `${chatWidth}px` }"
    >
      <!-- LEFT: RESIDENT LIST -->
      <BaseCard class="roster-card" padding="sm">
        <div class="roster-filters stack">
          <div class="search-wrap">
            <Search :size="13" class="search-ico" />
            <input
              v-model="searchQuery"
              class="filter-input"
              placeholder="Search agents..."
            />
          </div>
          <select v-model="categoryFilter" class="filter-select">
            <option value="all">All Categories</option>
            <option value="master">Master Butler</option>
            <option value="town_planner">Town Planner</option>
            <option value="bots">Bots</option>
            <option value="minions">Minions</option>
            <option value="scouts">Scouts</option>
            <option value="people">People (Household)</option>
          </select>
        </div>

        <div v-if="groupedItems.length === 0" class="muted-sm" style="padding: 12px 6px">
          <template v-if="categoryFilter === 'scouts'">
            No scouts configured yet. Create one in
            <a href="#" @click.prevent="$router.push('/workflows')">Workflows</a>.
          </template>
          <template v-else>No matching agents found.</template>
        </div>

        <div v-for="grp in groupedItems" :key="grp.key" class="roster-group">
          <div class="group-label">{{ grp.label }}</div>
          <button
            v-for="item in grp.items"
            :key="item.id"
            class="roster-item"
            :class="{ active: item.id === selectedId }"
            @click="selectItem(item)"
          >
            <span
              class="accent-dot"
              :style="{ background: item.traits?.accent_color || '#38BDF8' }"
            />
            <span class="roster-name">{{ item.name }}</span>
            <span
              v-if="item.template_update_available"
              class="update-dot"
              title="Developer template update available"
            />
          </button>
        </div>
      </BaseCard>

      <div
        class="splitter"
        role="separator"
        aria-orientation="vertical"
        aria-label="Resize roster and editor"
        title="Drag to resize · Double-click to reset"
        @mousedown="startResize('left')"
        @dblclick="resetPaneWidth('left')"
      >
        <div class="drag-grip" />
      </div>

      <!-- CENTER: SOUL / PERSONALITY EDITOR -->
      <BaseCard v-if="selectedItem" class="editor-card stack">
        <div
          v-if="selectedItem.template_update_available"
          class="template-update-banner row-between"
        >
          <div style="font-size: 12px;">
            <strong style="color: var(--status-approval);">Template update available</strong>
            <span class="muted">
              — newer shipped defaults for
              <code class="mono">{{ (selectedItem.template_updated_files || []).join(', ') }}</code>
              ({{ selectedItem.template_provider_id }}).
            </span>
          </div>
          <BaseButton
            size="sm"
            variant="secondary"
            :loading="loadingTemplatePreview"
            @click="loadTemplateIntoEditor"
          >
            <GitCompare :size="13" />
            Load Template Diff
          </BaseButton>
        </div>

        <div class="row-between">
          <div>
            <div class="row">
              <template v-if="editingName && !selectedItem.is_person && !selectedItem.is_oob">
                <input
                  ref="renameInputRef"
                  v-model="renameDraft"
                  class="rename-input"
                  maxlength="80"
                  placeholder="Agent display name"
                  :disabled="renaming"
                  @keydown.enter.prevent="saveRename"
                  @keydown.esc.prevent="cancelRename"
                />
                <BaseButton
                  size="sm"
                  variant="primary"
                  title="Save name (Enter)"
                  :loading="renaming"
                  @click="saveRename"
                >
                  <Check :size="13" />
                </BaseButton>
                <BaseButton
                  size="sm"
                  variant="ghost"
                  title="Cancel (Esc)"
                  :disabled="renaming"
                  @click="cancelRename"
                >
                  <X :size="13" />
                </BaseButton>
              </template>
              <template v-else>
                <strong class="editor-title">{{ selectedItem.name }}</strong>
                <BaseButton
                  v-if="!selectedItem.is_person && !selectedItem.is_oob"
                  size="sm"
                  variant="ghost"
                  title="Rename agent"
                  aria-label="Rename agent"
                  @click="startRename"
                >
                  <Pencil :size="13" />
                </BaseButton>
              </template>
              <BaseBadge tone="neutral">{{ selectedItem.kind }}</BaseBadge>
            </div>
            <div v-if="selectedItem.summary" class="muted-sm">{{ selectedItem.summary }}</div>
            <div class="muted-sm">
              {{
                selectedItem.is_person
                  ? 'data/users/' + selectedItem.id + '/personality.md'
                  : centerTab === 'prompt'
                    ? 'prompt.md'
                    : centerTab === 'skills'
                      ? 'skills.md'
                      : centerTab === 'llm'
                        ? 'Runtime LLM Config'
                        : 'soul.md'
              }}
            </div>
          </div>
          <div v-if="centerTab === 'soul' || selectedItem.is_person" class="row">
            <BaseButton
              size="sm"
              variant="ghost"
              title="Undo (Ctrl+Z)"
              :disabled="undoStack.length === 0"
              @click="undoDraft"
            >
              <Undo2 :size="13" />
            </BaseButton>
            <BaseButton
              size="sm"
              variant="ghost"
              title="Redo (Ctrl+Y)"
              :disabled="redoStack.length === 0"
              @click="redoDraft"
            >
              <Redo2 :size="13" />
            </BaseButton>
            <BaseButton
              size="sm"
              :variant="showDiff ? 'primary' : 'secondary'"
              :disabled="!hasChanges && !showDiff"
              @click="showDiff = !showDiff"
            >
              <GitCompare :size="13" />
              {{ showDiff ? 'Edit' : 'Diff' }}
              <span v-if="hasChanges" class="diff-count">
                +{{ diffStats.added }}/-{{ diffStats.removed }}
              </span>
            </BaseButton>
            <BaseButton size="sm" @click="openVersionHistory">
              <History :size="13" />
              History
            </BaseButton>
            <BaseButton size="sm" :loading="generating" @click="generateWithPlanner">
              <Sparkles :size="13" />
              Generate
            </BaseButton>
            <BaseButton variant="primary" size="sm" :loading="saving" @click="saveCurrent">
              <Save :size="13" />
              Save
            </BaseButton>
          </div>
          <div v-else-if="centerTab === 'prompt' || centerTab === 'skills'" class="row">
            <BaseButton
              size="sm"
              :variant="showDiff ? 'primary' : 'secondary'"
              :disabled="!hasChanges && !showDiff"
              @click="showDiff = !showDiff"
            >
              <GitCompare :size="13" />
              {{ showDiff ? 'Edit' : 'Diff' }}
              <span v-if="hasChanges" class="diff-count">
                +{{ diffStats.added }}/-{{ diffStats.removed }}
              </span>
            </BaseButton>
            <BaseButton variant="primary" size="sm" :loading="saving" @click="savePromptOrSkills">
              <Save :size="13" />
              Save {{ centerTab === 'prompt' ? 'prompt.md' : 'skills.md' }}
            </BaseButton>
          </div>
          <div v-else-if="centerTab === 'llm'" class="row">
            <BaseButton variant="primary" size="sm" :loading="saving" @click="saveLlmConfig">
              <Save :size="13" />
              Save LLM Config
            </BaseButton>
          </div>
        </div>

        <div v-if="!selectedItem.is_person" class="segmented editor-tabs">
          <button
            class="segmented-btn"
            :class="{ active: centerTab === 'soul' }"
            @click="centerTab = 'soul'"
          >
            soul.md
            <span v-if="hasSoulChanges" class="tab-dirty-dot" title="Unsaved changes" />
          </button>
          <button
            class="segmented-btn"
            :class="{ active: centerTab === 'prompt' }"
            @click="centerTab = 'prompt'"
          >
            prompt.md
            <span v-if="hasPromptChanges" class="tab-dirty-dot" title="Unsaved changes" />
          </button>
          <button
            class="segmented-btn"
            :class="{ active: centerTab === 'skills' }"
            @click="centerTab = 'skills'"
          >
            skills.md
            <span v-if="hasSkillsChanges" class="tab-dirty-dot" title="Unsaved changes" />
          </button>
          <button
            class="segmented-btn"
            :class="{ active: centerTab === 'llm' }"
            @click="centerTab = 'llm'"
          >
            <Cpu :size="12" />
            LLM &amp; Model
          </button>
        </div>

        <template v-if="centerTab === 'soul' || selectedItem.is_person">
          <div v-if="selectedItem.traits" class="trait-bar row">
            <BaseBadge v-if="selectedItem.traits.archetype" tone="neutral">
              {{ selectedItem.traits.archetype }}
            </BaseBadge>
            <BaseBadge v-if="selectedItem.traits.chronotype" tone="neutral">
              {{ selectedItem.traits.chronotype }}
            </BaseBadge>
            <BaseBadge
              v-for="v in selectedItem.traits.favorite_venues || []"
              :key="v"
              tone="working"
            >
              {{ v }}
            </BaseBadge>
          </div>

          <div v-if="showDiff" class="diff-view mono">
            <div
              v-for="(line, idx) in diffLines"
              :key="idx"
              class="diff-line"
              :class="line.kind"
            >
              <span class="diff-prefix">{{ line.kind === 'add' ? '+' : line.kind === 'del' ? '-' : ' ' }}</span>
              <span class="diff-text">{{ line.text || ' ' }}</span>
            </div>
          </div>
          <textarea
            v-else
            :value="draftContent"
            class="soul-textarea mono"
            placeholder="Write soul.md or click 'Generate'..."
            @input="pushDraft(($event.target as HTMLTextAreaElement).value)"
            @keydown="onEditorKeydown"
          />
        </template>

        <template v-else-if="centerTab === 'prompt'">
          <div v-if="showDiff" class="diff-view mono">
            <div
              v-for="(line, idx) in diffLines"
              :key="idx"
              class="diff-line"
              :class="line.kind"
            >
              <span class="diff-prefix">{{ line.kind === 'add' ? '+' : line.kind === 'del' ? '-' : ' ' }}</span>
              <span class="diff-text">{{ line.text || ' ' }}</span>
            </div>
          </div>
          <textarea
            v-else
            v-model="draftPrompt"
            class="soul-textarea mono"
            placeholder="Agent system prompt (prompt.md)..."
          />
        </template>

        <template v-else-if="centerTab === 'skills'">
          <div v-if="showDiff" class="diff-view mono">
            <div
              v-for="(line, idx) in diffLines"
              :key="idx"
              class="diff-line"
              :class="line.kind"
            >
              <span class="diff-prefix">{{ line.kind === 'add' ? '+' : line.kind === 'del' ? '-' : ' ' }}</span>
              <span class="diff-text">{{ line.text || ' ' }}</span>
            </div>
          </div>
          <textarea
            v-else
            v-model="draftSkills"
            class="soul-textarea mono"
            placeholder="Agent domain skills & playbooks (skills.md)..."
          />
        </template>

        <div v-else-if="centerTab === 'llm'" class="stack llm-panel">
          <label class="stack" style="gap: 4px">
            <span class="muted-sm">LLM Endpoint</span>
            <select v-model="draftEndpointId" class="filter-select">
              <option value="">Default Endpoint</option>
              <option v-for="ep in llmEndpoints" :key="ep.id" :value="ep.id">
                {{ ep.display_name }} ({{ ep.default_model || ep.id }})
              </option>
            </select>
          </label>
          <label class="stack" style="gap: 4px">
            <span class="muted-sm">Model Name Override (optional)</span>
            <input
              v-model="draftModelName"
              class="filter-select mono"
              placeholder="Leave blank to use endpoint default model"
            />
          </label>
        </div>
      </BaseCard>

      <template v-if="plannerOpen">
        <div
          class="splitter"
          role="separator"
          aria-orientation="vertical"
          aria-label="Resize editor and Town Planner chat"
          title="Drag to resize · Double-click to reset"
          @mousedown="startResize('right')"
          @dblclick="resetPaneWidth('right')"
        >
          <div class="drag-grip" />
        </div>

        <!-- RIGHT: EXCLUSIVE TOWN PLANNER CHAT -->
        <BaseCard class="chat-card stack">
          <div class="row-between">
            <div class="row">
              <MessageSquare :size="15" />
              <strong>Town Planner Chat</strong>
            </div>
            <div class="row">
              <BaseBadge tone="online">Office</BaseBadge>
              <BaseButton
                size="sm"
                variant="ghost"
                aria-label="Hide Town Planner Chat"
                title="Hide Town Planner Chat"
                @click="togglePlanner"
              >
                <X :size="14" />
              </BaseButton>
            </div>
          </div>
        <div class="chat-log stack">
          <div
            v-for="(m, idx) in chatMessages"
            :key="idx"
            class="chat-bubble"
            :class="m.role"
          >
            <div class="bubble-text">{{ m.content }}</div>
            <BaseButton
              v-if="m.suggested_content"
              size="sm"
              variant="primary"
              class="apply-btn"
              @click="applyDraft(m.suggested_content!)"
            >
              <Check :size="13" />
              Apply Draft to Editor
            </BaseButton>
          </div>
        </div>
        <form class="chat-form row" @submit.prevent="sendPlannerChat">
          <input
            v-model="chatInput"
            class="chat-input"
            :placeholder="selectedItem ? `Ask Town Planner about ${selectedItem.name}...` : 'Ask Town Planner...'"
            :disabled="chatSending"
          />
          <BaseButton variant="primary" size="sm" type="submit" :loading="chatSending">
            <Send :size="13" />
          </BaseButton>
        </form>
      </BaseCard>
      </template>
    </div>

    <!-- SOUL DIRECTOR SETTINGS MODAL -->
    <BaseModal
      :open="directorOpen"
      title="Soul Director Settings (Town Planning Office)"
      @close="directorOpen = false"
    >
      <div class="stack">
        <label class="stack" style="gap: 4px">
          <span class="muted-sm">Director Mode</span>
          <select v-model="directorState.mode" class="filter-select">
            <option value="live">Live (LLM-directed city life)</option>
            <option value="events_only">Events Only</option>
            <option value="off">Off (programmatic idle only)</option>
          </select>
        </label>
        <label class="stack" style="gap: 4px">
          <span class="muted-sm">LLM Endpoint</span>
          <select v-model="directorState.llm_endpoint_id" class="filter-select">
            <option value="">Default Endpoint</option>
            <option v-for="ep in llmEndpoints" :key="ep.id" :value="ep.id">
              {{ ep.display_name }}
            </option>
          </select>
        </label>
        <label class="stack" style="gap: 4px">
          <span class="muted-sm">Model Override (optional)</span>
          <input
            v-model="directorState.model_name"
            class="filter-select mono"
            placeholder="Endpoint default model"
          />
        </label>
        <label class="stack" style="gap: 4px">
          <span class="muted-sm">Tick Interval (seconds)</span>
          <input
            v-model.number="directorState.interval_sec"
            type="number"
            min="15"
            max="600"
            class="filter-select mono"
          />
        </label>
      </div>
      <template #footer>
        <BaseButton @click="directorOpen = false">Cancel</BaseButton>
        <BaseButton variant="primary" :loading="directorSaving" @click="saveDirectorConfig">
          Save Director Settings
        </BaseButton>
      </template>
    </BaseModal>

    <!-- VERSION HISTORY MODAL -->
    <BaseModal
      :open="historyOpen"
      :title="selectedItem ? `Version History: ${selectedItem.name}` : 'Version History'"
      @close="historyOpen = false"
    >
      <div v-if="historyLoading" class="muted-sm">Loading versions…</div>
      <div v-else-if="versions.length === 0" class="muted-sm">
        No saved versions yet. Each Save automatically creates a new version snapshot.
      </div>
      <div v-else class="stack registry-list">
        <div v-for="v in versions" :key="v.version_id" class="registry-item">
          <div class="row-between">
            <div class="row">
              <BaseBadge tone="working">v{{ v.version_num }}</BaseBadge>
              <span class="mono muted-sm">{{ v.created_at }}</span>
            </div>
            <BaseButton
              size="sm"
              :loading="restoringVersion === v.version_id"
              @click="restoreVersion(v)"
            >
              <RotateCcw :size="12" />
              Restore
            </BaseButton>
          </div>
          <pre class="mono prompt-pre">{{ v.preview }}</pre>
        </div>
      </div>
      <template #footer>
        <BaseButton @click="historyOpen = false">Close</BaseButton>
      </template>
    </BaseModal>

    <!-- READ-ONLY TOWN REGISTRY MODAL -->
    <BaseModal
      :open="registryOpen"
      title="Town Registry (Read-Only · Code Generated)"
      @close="registryOpen = false"
    >
      <div class="stack registry-list">
        <div v-for="p in townPlaces" :key="p.id" class="registry-item">
          <div class="row-between">
            <strong>{{ p.name }}</strong>
            <div class="row">
              <code class="mono muted-sm">{{ p.id }}</code>
              <BaseBadge :tone="p.visit_allowed ? 'online' : 'neutral'">
                {{ p.visit_allowed ? 'visitable' : 'landmark' }}
              </BaseBadge>
            </div>
          </div>
          <div class="muted-sm">{{ p.district }} · {{ p.vibe }}</div>
          <div class="reg-desc">{{ p.description }}</div>
        </div>
      </div>
      <template #footer>
        <BaseButton @click="registryOpen = false">Close</BaseButton>
      </template>
    </BaseModal>

    <BaseModal
      :open="learningOpen"
      title="Self-Learning Loop (reflect · ruminate · meditate)"
      size="lg"
      @close="learningOpen = false"
    >
      <LearningPanel v-if="learningOpen" />
      <template #footer>
        <BaseButton @click="learningOpen = false">Close</BaseButton>
      </template>
    </BaseModal>
  </div>
</template>

<style scoped>
.souls-page {
  flex: 1;
  height: 100%;
  min-height: 520px;
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.souls-grid {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: var(--roster-w, 200px) 10px minmax(0, 1fr);
  gap: 0;
  align-items: stretch;
}

.souls-grid.planner-open {
  grid-template-columns: var(--roster-w, 200px) 10px minmax(0, 1fr) 10px var(--chat-w, 300px);
}

.souls-grid.dragging {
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
.souls-grid.dragging .drag-grip {
  background: var(--accent-primary);
  height: 68px;
}

@media (max-width: 1100px) {
  .souls-page {
    height: auto;
  }
  .souls-grid {
    grid-template-columns: 1fr;
    gap: var(--space-2);
  }
  .splitter {
    display: none;
  }
}

.roster-card {
  height: 100%;
  overflow-y: auto;
}

.editor-card {
  height: 100%;
  display: flex;
  flex-direction: column;
  min-height: 0;
}

.roster-filters {
  gap: 6px;
  margin-bottom: var(--space-2);
  padding-bottom: var(--space-2);
  border-bottom: 1px solid var(--border);
}

.search-wrap {
  position: relative;
  display: flex;
  align-items: center;
}

.search-ico {
  position: absolute;
  left: 8px;
  color: var(--text-muted);
  pointer-events: none;
}

.filter-input {
  width: 100%;
  padding: 5px 8px 5px 26px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--bg-surface);
  color: var(--text);
  font-size: var(--text-xs);
}

.filter-select {
  width: 100%;
  height: 30px;
  padding: 0 26px 0 8px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background-color: var(--bg-surface);
  color: var(--text);
  font-size: var(--text-xs);
}

.editor-tabs {
  width: fit-content;
  flex-wrap: wrap;
}

.llm-panel {
  max-width: 460px;
  padding-top: 8px;
}

.roster-group {
  margin-bottom: var(--space-3);
}

.group-label {
  font-size: 11px;
  font-weight: 700;
  text-transform: uppercase;
  color: var(--text-muted);
  padding: 4px 6px;
}

.roster-item {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 8px;
  border-radius: var(--radius-sm);
  border: 1px solid transparent;
  background: transparent;
  color: var(--text);
  font-size: var(--text-sm);
  cursor: pointer;
  text-align: left;
}

.roster-item:hover {
  background: var(--bg-elevated);
}

.roster-item.active {
  background: var(--accent-soft);
  border-color: color-mix(in srgb, var(--accent-primary) 35%, transparent);
  font-weight: 600;
}

.accent-dot {
  width: 8px;
  height: 8px;
  border-radius: var(--radius-full);
  flex-shrink: 0;
}

.rename-input {
  height: 28px;
  min-width: 180px;
  max-width: 300px;
  padding: 0 8px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--accent);
  background: var(--bg-elevated);
  color: var(--text);
  font-size: var(--text-sm);
  font-weight: 600;
  outline: none;
}

.roster-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.editor-title {
  font-size: var(--text-base);
}

.muted-sm {
  font-size: 11px;
  color: var(--text-muted);
}

.trait-bar {
  flex-wrap: wrap;
  gap: 6px;
}

.prompt-preview {
  padding: 6px 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--bg-elevated);
}

.prompt-preview summary {
  cursor: pointer;
  font-weight: 600;
}

.prompt-pre {
  margin: 6px 0 0;
  white-space: pre-wrap;
  max-height: 150px;
  overflow-y: auto;
  font-size: 11.5px;
  color: var(--text-secondary);
}

.diff-count {
  font-size: 11px;
  font-family: monospace;
  opacity: 0.9;
}

.diff-view {
  flex: 1;
  min-height: 220px;
  overflow-y: auto;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--bg-surface);
  font-size: 12px;
  line-height: 1.5;
  padding: 6px 0;
}

.diff-line {
  display: flex;
  padding: 1px 10px;
  white-space: pre-wrap;
  word-break: break-word;
  border-left: 2px solid transparent;
}

.diff-line.add {
  background: color-mix(in srgb, var(--status-online) 14%, transparent);
  border-left-color: var(--status-online);
  color: var(--text);
}

.diff-line.add .diff-prefix {
  color: var(--status-online);
}

.diff-line.del {
  background: color-mix(in srgb, var(--status-danger) 14%, transparent);
  border-left-color: var(--status-danger);
  color: var(--text);
}

.diff-line.del .diff-prefix {
  color: var(--status-danger);
}

.diff-line.same {
  color: var(--text-secondary);
}

.diff-prefix {
  width: 16px;
  flex-shrink: 0;
  user-select: none;
  font-weight: 700;
}

.soul-textarea {
  flex: 1;
  min-height: 220px;
  width: 100%;
  padding: 12px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--bg-surface);
  color: var(--text);
  font-size: 12.5px;
  line-height: 1.5;
  resize: none;
}

.chat-card {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.chat-log {
  flex: 1;
  overflow-y: auto;
  gap: var(--space-2);
  padding-right: 4px;
}

.chat-bubble {
  padding: 8px 10px;
  border-radius: var(--radius-sm);
  font-size: var(--text-sm);
  white-space: pre-wrap;
}

.chat-bubble.user {
  background: var(--accent-soft);
  align-self: flex-end;
}

.chat-bubble.assistant {
  background: var(--bg-elevated);
  border: 1px solid var(--border);
}

.apply-btn {
  margin-top: 8px;
}

.chat-form {
  gap: 6px;
}

.chat-input {
  flex: 1;
  padding: 7px 10px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  background: var(--bg-surface);
  color: var(--text);
  font-size: var(--text-sm);
}

.registry-list {
  max-height: 60vh;
  overflow-y: auto;
}

.registry-item {
  padding: var(--space-2);
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.reg-desc {
  font-size: var(--text-sm);
  color: var(--text-secondary);
}
.update-dot {
  width: 7px;
  height: 7px;
  border-radius: var(--radius-full);
  background: var(--status-approval);
  margin-left: auto;
  flex-shrink: 0;
}
.template-update-banner {
  padding: 8px 12px;
  border-radius: var(--radius-sm);
  border: 1px solid color-mix(in srgb, var(--status-approval) 35%, transparent);
  background: color-mix(in srgb, var(--status-approval) 10%, transparent);
  gap: 10px;
}
.tab-dirty-dot {
  display: inline-block;
  width: 6px;
  height: 6px;
  border-radius: var(--radius-full);
  background: var(--status-approval);
  margin-left: 5px;
  vertical-align: middle;
}
</style>
