<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue';
import QRCode from 'qrcode';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import BaseCard from '@/components/base/BaseCard.vue';
import BaseInput from '@/components/base/BaseInput.vue';
import BaseModal from '@/components/base/BaseModal.vue';
import BaseSelect from '@/components/base/BaseSelect.vue';
import { useApi } from '@/composables/useApi';
import { useAuthStore, type UserInfo } from '@/stores/auth';
import { useUiStore } from '@/stores/ui';

interface EndpointRow {
  id: string;
  display_name: string;
  provider_type: string;
  base_url: string;
  default_model: string;
  is_default_master?: number | boolean;
  is_default_specialist?: number | boolean;
  extra_config_json?: string;
}

interface TokenBudgetState {
  context_window: number | string;
  compact_ratio: number;
  max_summary_chars: number;
  prior_tool_max_chars: number;
  max_tool_result_chars: number;
  tool_preview_chars: number;
  deferred_tool_threshold: number;
  deferred_schema_bytes: number;
  tool_desc_max_len: number;
  tool_timeout_sec: number;
  max_iterations_override: number | string;
}

const TINY_8K_BUDGET: TokenBudgetState = {
  context_window: 8192,
  compact_ratio: 0.75,
  max_summary_chars: 1800,
  prior_tool_max_chars: 400,
  max_tool_result_chars: 6000,
  tool_preview_chars: 2800,
  deferred_tool_threshold: 16,
  deferred_schema_bytes: 16000,
  tool_desc_max_len: 220,
  tool_timeout_sec: 30,
  max_iterations_override: '',
};

const MEDIUM_32K_BUDGET: TokenBudgetState = {
  context_window: 32768,
  compact_ratio: 0.8,
  max_summary_chars: 4000,
  prior_tool_max_chars: 1500,
  max_tool_result_chars: 28000,
  tool_preview_chars: 8000,
  deferred_tool_threshold: 32,
  deferred_schema_bytes: 48000,
  tool_desc_max_len: 320,
  tool_timeout_sec: 45,
  max_iterations_override: '',
};

const LARGE_128K_BUDGET: TokenBudgetState = {
  context_window: 128000,
  compact_ratio: 0.85,
  max_summary_chars: 8000,
  prior_tool_max_chars: 4000,
  max_tool_result_chars: 60000,
  tool_preview_chars: 12000,
  deferred_tool_threshold: 64,
  deferred_schema_bytes: 96000,
  tool_desc_max_len: 500,
  tool_timeout_sec: 60,
  max_iterations_override: '',
};

interface EndpointDraft {
  id: string;
  display_name: string;
  base_url: string;
  default_model: string;
  api_key: string;
  is_default_master: boolean;
  is_default_specialist: boolean;
  isNew: boolean;
}

interface VectorConfigState {
  active_collection: string;
  model_name: string;
  dimensions: number;
  provider: string;
  total_vectors: number;
}

interface RerankerConfigState {
  enabled: boolean;
  base_url: string;
  model_name: string;
  top_k: number;
}

const { request } = useApi();
const auth = useAuthStore();
const ui = useUiStore();

type TabId = 'models' | 'people';
const tabs = computed<{ id: TabId; label: string }[]>(() => [
  { id: 'models', label: 'Models & AI' },
  { id: 'people', label: auth.isOwner ? 'People & Profile' : 'My Profile' },
]);
const activeTab = ref<TabId>('models');

// ---- Models tab -------------------------------------------------------
const endpoints = ref<EndpointRow[]>([]);
const discoveredModels = ref<Record<string, string[]>>({});
const testing = ref<Record<string, boolean>>({});
const saving = ref(false);

// ---- Token & Tool Budget modal ----------------------------------------
const budgetModalEp = ref<EndpointRow | null>(null);
const savingBudget = ref(false);
const budgetForm = reactive<TokenBudgetState>({ ...TINY_8K_BUDGET });

function openBudgetModal(ep: EndpointRow) {
  budgetModalEp.value = ep;
  let parsed: Partial<TokenBudgetState> = {};
  try {
    const extra = JSON.parse(ep.extra_config_json || '{}') as Record<string, unknown>;
    if (extra.token_budget && typeof extra.token_budget === 'object') {
      parsed = extra.token_budget as Partial<TokenBudgetState>;
    }
  } catch {
    parsed = {};
  }
  Object.assign(budgetForm, TINY_8K_BUDGET, {
    ...parsed,
    context_window: parsed.context_window ?? 8192,
    max_iterations_override: parsed.max_iterations_override ?? '',
  });
}

function applyBudgetPreset(preset: TokenBudgetState) {
  Object.assign(budgetForm, preset);
}

async function saveBudget() {
  const ep = budgetModalEp.value;
  if (!ep) return;
  savingBudget.value = true;
  try {
    const payload = {
      context_window: budgetForm.context_window ? Number(budgetForm.context_window) : null,
      compact_ratio: Number(budgetForm.compact_ratio),
      max_summary_chars: Number(budgetForm.max_summary_chars),
      prior_tool_max_chars: Number(budgetForm.prior_tool_max_chars),
      max_tool_result_chars: Number(budgetForm.max_tool_result_chars),
      tool_preview_chars: Number(budgetForm.tool_preview_chars),
      deferred_tool_threshold: Number(budgetForm.deferred_tool_threshold),
      deferred_schema_bytes: Number(budgetForm.deferred_schema_bytes),
      tool_desc_max_len: Number(budgetForm.tool_desc_max_len),
      tool_timeout_sec: Number(budgetForm.tool_timeout_sec),
      max_iterations_override: budgetForm.max_iterations_override
        ? Number(budgetForm.max_iterations_override)
        : null,
    };
    const res = await request<{ endpoint: EndpointRow }>(
      `/api/v1/llm-endpoints/${encodeURIComponent(ep.id)}/budget`,
      {
        method: 'PUT',
        body: JSON.stringify(payload),
      },
    );
    const idx = endpoints.value.findIndex((e) => e.id === ep.id);
    if (idx !== -1 && res.endpoint) {
      endpoints.value[idx] = res.endpoint;
    }
    ui.showToast(`Saved token budget for ${ep.display_name}`, 'success');
    budgetModalEp.value = null;
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    savingBudget.value = false;
  }
}
const draft = ref<EndpointDraft | null>(null);
const draftErrors = reactive<{ id?: string; base_url?: string; default_model?: string }>({});

const isMaster = (ep: EndpointRow) => Boolean(ep.is_default_master);
const isSpecialist = (ep: EndpointRow) => Boolean(ep.is_default_specialist);
const modelOptions = computed(() => {
  const d = draft.value;
  if (!d) return [];
  const found = discoveredModels.value[d.id] ?? [];
  return d.default_model && !found.includes(d.default_model) ? [d.default_model, ...found] : found;
});

function startAdd() {
  clearErrors();
  draft.value = {
    id: '',
    display_name: '',
    base_url: '',
    default_model: '',
    api_key: '',
    is_default_master: false,
    is_default_specialist: false,
    isNew: true,
  };
}

function startEdit(ep: EndpointRow) {
  clearErrors();
  draft.value = {
    id: ep.id,
    display_name: ep.display_name,
    base_url: ep.base_url,
    default_model: ep.default_model,
    api_key: '',
    is_default_master: isMaster(ep),
    is_default_specialist: isSpecialist(ep),
    isNew: false,
  };
}

function cancelEdit() {
  draft.value = null;
  clearErrors();
}

function clearErrors() {
  draftErrors.id = undefined;
  draftErrors.base_url = undefined;
  draftErrors.default_model = undefined;
}

function validate(d: EndpointDraft): boolean {
  clearErrors();
  if (!d.id.trim()) draftErrors.id = 'Endpoint ID is required';
  if (!/^https?:\/\/.+/i.test(d.base_url.trim())) {
    draftErrors.base_url = 'Enter a full URL, e.g. http://192.168.0.8:8000/v1';
  }
  if (!d.default_model.trim()) draftErrors.default_model = 'Default model is required';
  return !draftErrors.id && !draftErrors.base_url && !draftErrors.default_model;
}

async function postEndpoint(row: {
  id: string;
  display_name: string;
  base_url: string;
  default_model: string;
  api_key?: string;
  is_default_master: boolean;
  is_default_specialist: boolean;
}) {
  await request('/api/v1/llm-endpoints', {
    method: 'POST',
    body: JSON.stringify({
      id: row.id.trim(),
      display_name: row.display_name.trim() || row.id.trim(),
      provider_type: 'openai_compatible',
      base_url: row.base_url.trim(),
      default_model: row.default_model.trim(),
      api_key: row.api_key?.trim() || undefined,
      is_default_master: row.is_default_master,
      is_default_specialist: row.is_default_specialist,
    }),
  });
}

async function saveDraft() {
  const d = draft.value;
  if (!d || !validate(d)) return;
  saving.value = true;
  try {
    await postEndpoint(d);
    ui.showToast(`Saved endpoint ${d.id}`, 'success');
    draft.value = null;
    await loadAll();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    saving.value = false;
  }
}

async function setDefault(ep: EndpointRow, role: 'master' | 'specialist') {
  try {
    await postEndpoint({
      id: ep.id,
      display_name: ep.display_name,
      base_url: ep.base_url,
      default_model: ep.default_model,
      is_default_master: role === 'master' ? true : isMaster(ep),
      is_default_specialist: role === 'specialist' ? true : isSpecialist(ep),
    });
    ui.showToast(`${ep.display_name} is now the default for ${role}`, 'success');
    await loadAll();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function testConnection(id: string) {
  if (!id) return;
  testing.value[id] = true;
  try {
    const res = await request<{ models: string[] }>(
      `/api/v1/llm-endpoints/${encodeURIComponent(id)}/models`,
    );
    discoveredModels.value[id] = res.models;
    ui.showToast(`Connected to ${id}: ${res.models.length} model(s) found`, 'success');
  } catch (err) {
    discoveredModels.value[id] = [];
    ui.showToast(`Cannot reach ${id}: ${(err as Error).message}`, 'danger');
  } finally {
    testing.value[id] = false;
  }
}

const applying = ref<Record<string, boolean>>({});
const applyAllTarget = ref<EndpointRow | null>(null);

interface AgentRow {
  id: string;
  category?: string;
  status?: string;
  llm_endpoint_id?: string | null;
}

/** Open confirmation modal to point every LLM-backed agent at this endpoint + default model. */
function applyToAll(ep: EndpointRow) {
  applyAllTarget.value = ep;
}

async function confirmApplyToAll() {
  const ep = applyAllTarget.value;
  if (!ep) return;
  applyAllTarget.value = null;
  applying.value[ep.id] = true;
  try {
    const { items } = await request<{ items: AgentRow[] }>('/api/v1/agents');
    const llmAgents = items.filter((a) => a.llm_endpoint_id);
    let updated = 0;
    let restartFailed = 0;
    for (const a of llmAgents) {
      await request(`/api/v1/agents/${encodeURIComponent(a.id)}/runtime`, {
        method: 'PATCH',
        body: JSON.stringify({ llm_endpoint_id: ep.id, model_name: ep.default_model }),
      });
      updated += 1;
      if (
        a.status === 'online' &&
        a.category !== 'minion' &&
        a.category !== 'scout' &&
        a.category !== 'soul_planner'
      ) {
        try {
          await request(`/api/v1/agents/${encodeURIComponent(a.id)}/restart`, { method: 'POST' });
        } catch {
          restartFailed += 1;
        }
      }
    }
    ui.showToast(
      restartFailed
        ? `Updated ${updated} agents; ${restartFailed} need a manual restart`
        : `Applied ${ep.default_model} to ${updated} agents`,
      restartFailed ? 'info' : 'success',
    );
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    applying.value[ep.id] = false;
  }
}

function pickModel(ep: EndpointRow, model: string) {
  void postEndpoint({
    id: ep.id,
    display_name: ep.display_name,
    base_url: ep.base_url,
    default_model: model,
    is_default_master: isMaster(ep),
    is_default_specialist: isSpecialist(ep),
  })
    .then(() => {
      ui.showToast(`${ep.display_name} now uses ${model}`, 'success');
      return loadAll();
    })
    .catch((err: Error) => ui.showToast(err.message, 'danger'));
}

// ---- Memory tab -------------------------------------------------------
const vectorState = ref<VectorConfigState | null>(null);
const embBaseUrl = ref('');
const embModel = ref('BAAI/bge-m3');
const embDims = ref('1024');
const savingEmb = ref(false);

const rerankState = ref<RerankerConfigState | null>(null);
const rerankEnabled = ref(false);
const rerankBaseUrl = ref('');
const rerankModel = ref('BAAI/bge-reranker-v2-m3');
const rerankTopK = ref('20');
const savingRerank = ref(false);

// ---- Voice / Audio (TTS & STT) -----------------------------------------
interface AudioConfigState {
  base_url: string;
  llm_endpoint_id: string;
  stt_model: string;
  tts_model: string;
  tts_voice: string;
  tts_format: 'mp3' | 'wav' | 'opus' | 'aac';
  source: string;
}
const audioState = ref<AudioConfigState | null>(null);
const audioEndpointId = ref('');
const audioBaseUrl = ref('');
const audioTtsModel = ref('kokoro');
const audioTtsVoice = ref('bm_george');
const audioTtsFormat = ref<'mp3' | 'wav' | 'opus' | 'aac'>('mp3');
const audioSttModel = ref('whisper-large-v3-turbo');
const savingAudio = ref(false);
const testingAudio = ref(false);
const kokoroVoices = [
  { id: 'bm_george', label: 'George (British Male · Butler)' },
  { id: 'bf_emma', label: 'Emma (British Female)' },
  { id: 'af_heart', label: 'Heart (American Female · Warm)' },
  { id: 'af_bella', label: 'Bella (American Female · Clear)' },
  { id: 'af_nicole', label: 'Nicole (American Female · Soft)' },
  { id: 'af_sky', label: 'Sky (American Female · Bright)' },
  { id: 'am_adam', label: 'Adam (American Male · Calm)' },
  { id: 'am_michael', label: 'Michael (American Male · Natural)' },
];

// ---- My Profile & Personality tab (all users) --------------------------
const myProfile = reactive({
  display_name: '',
  email: '',
  dob: '',
  relationship_label: '',
  school_or_work: '',
  notes: '',
  avatar_color: '#38bdf8',
  avatar_style: 'neutral' as 'neutral' | 'male' | 'female',
  telegram_user_id: '',
});
const myPersonality = ref('');
const savingMyProfile = ref(false);
const passwordForm = reactive({
  current_password: '',
  new_password: '',
});
const changingPassword = ref(false);

async function changeMyPassword() {
  if (!passwordForm.current_password || passwordForm.new_password.length < 4) {
    ui.showToast('New password must be at least 4 characters', 'danger');
    return;
  }
  changingPassword.value = true;
  try {
    await request('/api/v1/auth/me/password', {
      method: 'POST',
      body: JSON.stringify(passwordForm),
    });
    passwordForm.current_password = '';
    passwordForm.new_password = '';
    ui.showToast('Password updated. Please sign in again.', 'success');
    auth.clear();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    changingPassword.value = false;
  }
}

async function loadMyProfile() {
  try {
    const [me, pers] = await Promise.all([
      request<UserInfo>('/api/v1/auth/me'),
      request<{ content: string }>('/api/v1/auth/me/personality'),
    ]);
    auth.updateCurrentUser(me);
    myProfile.display_name = me.display_name || '';
    myProfile.email = me.email || '';
    myProfile.dob = me.dob || '';
    myProfile.relationship_label = me.relationship_label || '';
    myProfile.school_or_work = me.school_or_work || '';
    myProfile.notes = me.notes || '';
    myProfile.avatar_color = me.avatar_color || '#38bdf8';
    myProfile.avatar_style = me.avatar_style || 'neutral';
    myProfile.telegram_user_id = me.telegram_user_id || '';
    myPersonality.value = pers.content || '';
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function saveMyProfile() {
  savingMyProfile.value = true;
  try {
    const [updated] = await Promise.all([
      request<UserInfo>('/api/v1/auth/me/profile', {
        method: 'PATCH',
        body: JSON.stringify(myProfile),
      }),
      request('/api/v1/auth/me/personality', {
        method: 'PUT',
        body: JSON.stringify({ content: myPersonality.value }),
      }),
    ]);
    auth.updateCurrentUser(updated);
    ui.showToast('Profile & personality.md saved', 'success');
    if (auth.isOwner) await loadUsers();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    savingMyProfile.value = false;
  }
}

// ---- People tab (Owner-only) ------------------------------------------
const users = ref<UserInfo[]>([]);
const newUser = reactive({
  display_name: '',
  username: '',
  password: '',
  role: 'adult' as 'adult' | 'child',
  relationship_label: '',
  school_or_work: '',
  email: '',
  dob: '',
  avatar_style: 'neutral' as 'neutral' | 'male' | 'female',
});
const creatingUser = ref(false);
const pairPreview = ref<{
  display_name: string;
  pair_code: string;
  base_url: string;
  qr_data_url?: string;
} | null>(null);
const editingPerson = ref<UserInfo | null>(null);
const editPersonForm = reactive({
  display_name: '',
  email: '',
  dob: '',
  relationship_label: '',
  school_or_work: '',
  notes: '',
  avatar_color: '#38bdf8',
  avatar_style: 'neutral' as 'neutral' | 'male' | 'female',
  role: 'adult' as 'adult' | 'child',
  telegram_user_id: '',
  password: '',
});
const editPersonPersonality = ref('');
const savingPerson = ref(false);
const newRelTargetId = ref('');
const newRelType = ref('parent_of');

async function openEditPerson(u: UserInfo) {
  editingPerson.value = u;
  editPersonForm.display_name = u.display_name || '';
  editPersonForm.email = u.email || '';
  editPersonForm.dob = u.dob || '';
  editPersonForm.relationship_label = u.relationship_label || '';
  editPersonForm.school_or_work = u.school_or_work || '';
  editPersonForm.notes = u.notes || '';
  editPersonForm.avatar_color = u.avatar_color || '#38bdf8';
  editPersonForm.avatar_style = u.avatar_style || 'neutral';
  editPersonForm.role = u.role === 'child' ? 'child' : 'adult';
  editPersonForm.telegram_user_id = u.telegram_user_id || '';
  editPersonForm.password = '';
  newRelTargetId.value = users.value.find((x) => x.id !== u.id)?.id ?? '';
  try {
    const res = await request<{ content: string }>(
      `/api/v1/users/${encodeURIComponent(u.id)}/personality`,
    );
    editPersonPersonality.value = res.content || '';
  } catch {
    editPersonPersonality.value = '';
  }
}

async function saveEditedPerson() {
  if (!editingPerson.value) return;
  savingPerson.value = true;
  const uid = editingPerson.value.id;
  try {
    const patchPayload: Record<string, unknown> = {
      display_name: editPersonForm.display_name,
      email: editPersonForm.email,
      dob: editPersonForm.dob,
      relationship_label: editPersonForm.relationship_label,
      school_or_work: editPersonForm.school_or_work,
      notes: editPersonForm.notes,
      avatar_color: editPersonForm.avatar_color,
      avatar_style: editPersonForm.avatar_style,
      telegram_user_id: editPersonForm.telegram_user_id,
    };
    if (uid !== 'usr_primary') {
      patchPayload.role = editPersonForm.role;
      if (editPersonForm.password.trim()) {
        patchPayload.password = editPersonForm.password;
      }
    }
    await Promise.all([
      request<UserInfo>(`/api/v1/users/${encodeURIComponent(uid)}`, {
        method: 'PATCH',
        body: JSON.stringify(patchPayload),
      }),
      request(`/api/v1/users/${encodeURIComponent(uid)}/personality`, {
        method: 'PUT',
        body: JSON.stringify({ content: editPersonPersonality.value }),
      }),
    ]);
    editPersonForm.password = '';
    ui.showToast(`Saved ${editPersonForm.display_name}'s profile & personality.md`, 'success');
    await loadUsers();
    if (uid === auth.currentUser?.id) await loadMyProfile();
    editingPerson.value = users.value.find((x) => x.id === uid) ?? null;
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    savingPerson.value = false;
  }
}

async function addRelationship() {
  if (!editingPerson.value || !newRelTargetId.value) return;
  const uid = editingPerson.value.id;
  try {
    await request(`/api/v1/users/${encodeURIComponent(uid)}/relationships`, {
      method: 'POST',
      body: JSON.stringify({
        related_user_id: newRelTargetId.value,
        relation_type: newRelType.value,
      }),
    });
    await loadUsers();
    editingPerson.value = users.value.find((x) => x.id === uid) ?? null;
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function removeRelationship(uid: string, relId: string) {
  try {
    await request(`/api/v1/users/${encodeURIComponent(uid)}/relationships/${encodeURIComponent(relId)}`, {
      method: 'DELETE',
    });
    await loadUsers();
    editingPerson.value = users.value.find((x) => x.id === uid) ?? null;
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function loadUsers() {
  if (!auth.isOwner) return;
  try {
    const res = await request<{ items: UserInfo[] }>('/api/v1/users');
    users.value = res.items;
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function createUser() {
  if (!newUser.username.trim() || !newUser.display_name.trim() || !newUser.password) return;
  creatingUser.value = true;
  try {
    await request<UserInfo>('/api/v1/users', {
      method: 'POST',
      body: JSON.stringify({
        username: newUser.username.trim(),
        display_name: newUser.display_name.trim(),
        password: newUser.password,
        role: newUser.role,
        relationship_label: newUser.relationship_label.trim(),
        school_or_work: newUser.school_or_work.trim(),
        email: newUser.email.trim(),
        dob: newUser.dob.trim(),
        avatar_style: newUser.avatar_style,
      }),
    });
    ui.showToast(`Added ${newUser.display_name} (${newUser.role})`, 'success');
    newUser.display_name = '';
    newUser.username = '';
    newUser.password = '';
    newUser.relationship_label = '';
    newUser.school_or_work = '';
    newUser.email = '';
    newUser.dob = '';
    await loadUsers();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    creatingUser.value = false;
  }
}

async function toggleUserActive(u: UserInfo) {
  try {
    await request<UserInfo>(`/api/v1/users/${encodeURIComponent(u.id)}`, {
      method: 'PATCH',
      body: JSON.stringify({ is_active: !u.is_active }),
    });
    ui.showToast(`${u.display_name} ${u.is_active ? 'deactivated' : 'reactivated'}`, 'info');
    await loadUsers();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function generateUserQr(u: UserInfo) {
  try {
    const res = await request<{ pair_code: string; base_url: string }>('/api/v1/auth/pair/qr', {
      method: 'POST',
      body: JSON.stringify({ target_user_id: u.id }),
    });
    const qrDataUrl = await QRCode.toDataURL(
      JSON.stringify({ base_url: res.base_url, pair_code: res.pair_code }),
      { width: 180, margin: 1 },
    );
    pairPreview.value = {
      display_name: u.display_name,
      pair_code: res.pair_code,
      base_url: res.base_url,
      qr_data_url: qrDataUrl,
    };
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function loadAll() {
  try {
    const epRes = await request<{ items: EndpointRow[] }>('/api/v1/llm-endpoints');
    endpoints.value = epRes.items;
    await loadMyProfile();
    if (auth.isOwner) {
      const [vec, rrk, aud] = await Promise.all([
        request<VectorConfigState>('/api/v1/memory/vectors?limit=1'),
        request<RerankerConfigState>('/api/v1/memory/reranker/config'),
        request<AudioConfigState>('/api/v1/audio/status'),
      ]);
      vectorState.value = vec;
      embModel.value = vec.model_name;
      embDims.value = String(vec.dimensions);
      if (!embBaseUrl.value && epRes.items.length > 0) {
        embBaseUrl.value = epRes.items[0].base_url;
      }
      rerankState.value = rrk;
      rerankEnabled.value = rrk.enabled;
      rerankBaseUrl.value = rrk.base_url || embBaseUrl.value;
      rerankModel.value = rrk.model_name || 'BAAI/bge-reranker-v2-m3';
      rerankTopK.value = String(rrk.top_k || 20);
      audioState.value = aud;
      audioEndpointId.value = aud.llm_endpoint_id || '';
      audioBaseUrl.value = aud.base_url || '';
      audioTtsModel.value = aud.tts_model || 'kokoro';
      audioTtsVoice.value = aud.tts_voice || 'bm_george';
      audioTtsFormat.value = aud.tts_format || 'mp3';
      audioSttModel.value = aud.stt_model || 'whisper-large-v3-turbo';
      await loadUsers();
    }
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function saveRerankerConfig() {
  savingRerank.value = true;
  try {
    const updated = await request<RerankerConfigState>('/api/v1/memory/reranker/config', {
      method: 'PUT',
      body: JSON.stringify({
        enabled: rerankEnabled.value,
        base_url: rerankBaseUrl.value.trim() || undefined,
        model_name: rerankModel.value.trim() || undefined,
        top_k: Number(rerankTopK.value) || 20,
      }),
    });
    rerankState.value = updated;
    rerankEnabled.value = updated.enabled;
    rerankBaseUrl.value = updated.base_url;
    rerankModel.value = updated.model_name;
    rerankTopK.value = String(updated.top_k);
    ui.showToast(
      updated.enabled
        ? `Neural reranker enabled (${updated.model_name})`
        : 'Neural reranker disabled (using RRF)',
      'success',
    );
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    savingRerank.value = false;
  }
}

async function saveAudioConfig() {
  savingAudio.value = true;
  try {
    const updated = await request<AudioConfigState>('/api/v1/audio/config', {
      method: 'PUT',
      body: JSON.stringify({
        llm_endpoint_id: audioEndpointId.value,
        base_url: audioBaseUrl.value.trim(),
        tts_model: audioTtsModel.value.trim(),
        tts_voice: audioTtsVoice.value.trim(),
        tts_format: audioTtsFormat.value,
        stt_model: audioSttModel.value.trim(),
      }),
    });
    audioState.value = updated;
    audioEndpointId.value = updated.llm_endpoint_id || '';
    audioBaseUrl.value = updated.base_url || '';
    audioTtsModel.value = updated.tts_model || 'kokoro';
    audioTtsVoice.value = updated.tts_voice || 'bm_george';
    audioTtsFormat.value = updated.tts_format || 'mp3';
    audioSttModel.value = updated.stt_model || 'whisper-large-v3-turbo';
    ui.showToast(`Voice TTS updated (${updated.tts_model})`, 'success');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    savingAudio.value = false;
  }
}

async function testAudioTts() {
  testingAudio.value = true;
  try {
    const token = auth.accessToken || '';
    const resp = await fetch('/api/v1/audio/speech', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({
        text: "Hello, I'm Alberto. Your Hub voice is ready.",
        model: audioTtsModel.value.trim() || undefined,
        voice: audioTtsVoice.value.trim() || undefined,
        response_format: audioTtsFormat.value,
      }),
    });
    if (!resp.ok) {
      const errText = await resp.text();
      throw new Error(errText || `HTTP ${resp.status}`);
    }
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const player = new Audio(url);
    player.onended = () => URL.revokeObjectURL(url);
    await player.play();
  } catch (err) {
    ui.showToast(`TTS test failed: ${(err as Error).message}`, 'danger');
  } finally {
    testingAudio.value = false;
  }
}

async function saveEmbeddingConfig(rebuild = false) {
  savingEmb.value = true;
  try {
    const updated = await request<VectorConfigState>('/api/v1/memory/embeddings/config', {
      method: 'PUT',
      body: JSON.stringify({
        base_url: embBaseUrl.value.trim() || undefined,
        model_name: embModel.value.trim(),
        dimensions: Number(embDims.value) || 1024,
      }),
    });
    vectorState.value = updated;
    if (rebuild) {
      await request('/api/v1/memory/admin/rebuild-vectors', { method: 'POST' });
      ui.showToast('Saved embedding config & rebuilt vector index', 'success');
    } else {
      ui.showToast(`Updated embedding model to ${updated.model_name}`, 'success');
    }
    await loadAll();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    savingEmb.value = false;
  }
}

onMounted(() => void loadAll());
</script>

<template>
  <div class="page-container page-container--narrow stack">
    <div class="page-header">
      <div>
        <h1 class="page-header-title">Settings</h1>
        <p class="page-header-sub">Models, memory, and household profile configuration for Butler and specialist bots.</p>
      </div>
    </div>

    <div class="segmented" role="tablist" style="width: fit-content">
      <button
        v-for="t in tabs"
        :key="t.id"
        class="segmented-btn"
        :class="{ active: activeTab === t.id }"
        role="tab"
        :aria-selected="activeTab === t.id"
        :data-testid="`settings-tab-${t.id}`"
        @click="activeTab = t.id"
      >
        {{ t.label }}
      </button>
    </div>

    <!-- ===================== Models ===================== -->
    <div v-if="activeTab === 'models'" class="stack">
      <div class="row-between">
        <div>
          <h3 class="section-title">Chat models</h3>
          <p class="muted" style="margin: 2px 0 0">
            {{ endpoints.length }} endpoint{{ endpoints.length === 1 ? '' : 's' }} configured
          </p>
        </div>
        <BaseButton v-if="auth.isOwner && !draft" variant="primary" size="sm" @click="startAdd">+ Add endpoint</BaseButton>
      </div>

      <BaseCard v-if="draft && draft.isNew" class="stack">
        <strong>New LLM endpoint</strong>
        <div class="grid-2">
          <BaseInput v-model="draft.id" label="Endpoint ID" placeholder="mac-mini-omlx" monospace :error="draftErrors.id" />
          <BaseInput v-model="draft.display_name" label="Display name" placeholder="Mac mini (oMLX)" />
        </div>
        <BaseInput v-model="draft.base_url" label="Base URL" placeholder="http://192.168.0.8:8000/v1" monospace :error="draftErrors.base_url" />
        <div class="grid-2">
          <BaseInput v-model="draft.default_model" label="Default model" monospace :error="draftErrors.default_model" />
          <BaseInput v-model="draft.api_key" label="API key (stored encrypted in Vault)" type="password" />
        </div>
        <p class="muted" style="margin: 0">Save first, then use “Test connection” to pick a model from the server.</p>
        <div class="row">
          <BaseButton variant="primary" size="sm" :loading="saving" @click="saveDraft">Save endpoint</BaseButton>
          <BaseButton size="sm" @click="cancelEdit">Cancel</BaseButton>
        </div>
      </BaseCard>

      <BaseCard v-if="endpoints.length === 0 && !draft">
        <p class="muted">No LLM endpoints yet. Add one to let Butler talk to a model.</p>
      </BaseCard>

      <BaseCard v-for="ep in endpoints" :key="ep.id" class="stack">
        <!-- view mode -->
        <template v-if="!draft || draft.isNew || draft.id !== ep.id">
          <div class="row-between">
            <div class="row" style="flex-wrap: wrap">
              <strong>{{ ep.display_name }}</strong>
              <BaseBadge tone="neutral">{{ ep.id }}</BaseBadge>
              <BaseBadge v-if="isMaster(ep)" tone="online">Default · Butler</BaseBadge>
              <BaseBadge v-if="isSpecialist(ep)" tone="working">Default · Bots</BaseBadge>
            </div>
            <BaseBadge tone="neutral">{{ ep.provider_type }}</BaseBadge>
          </div>
          <div class="mono muted">{{ ep.base_url }} · {{ ep.default_model }}</div>

          <div v-if="discoveredModels[ep.id]?.length" class="row">
            <label class="field-label">Model</label>
            <select
              class="model-select mono"
              :value="ep.default_model"
              @change="pickModel(ep, ($event.target as HTMLSelectElement).value)"
            >
              <option v-if="!discoveredModels[ep.id].includes(ep.default_model)" :value="ep.default_model">
                {{ ep.default_model }} (not on server)
              </option>
              <option v-for="m in discoveredModels[ep.id]" :key="m" :value="m">{{ m }}</option>
            </select>
          </div>

          <div class="row" style="flex-wrap: wrap">
            <BaseButton size="sm" :loading="testing[ep.id]" @click="testConnection(ep.id)">Test connection</BaseButton>
            <template v-if="auth.isOwner">
              <BaseButton size="sm" @click="startEdit(ep)">Edit</BaseButton>
              <BaseButton size="sm" @click="openBudgetModal(ep)">Budget</BaseButton>
              <BaseButton size="sm" :loading="applying[ep.id]" @click="applyToAll(ep)">Apply to all agents</BaseButton>
              <BaseButton v-if="!isMaster(ep)" size="sm" @click="setDefault(ep, 'master')">Set default for Butler</BaseButton>
              <BaseButton v-if="!isSpecialist(ep)" size="sm" @click="setDefault(ep, 'specialist')">Set default for bots</BaseButton>
            </template>
          </div>
        </template>

        <!-- edit mode -->
        <template v-else>
          <strong>Edit {{ ep.display_name }}</strong>
          <div class="grid-2">
            <BaseInput v-model="draft.id" label="Endpoint ID" monospace disabled />
            <BaseInput v-model="draft.display_name" label="Display name" />
          </div>
          <BaseInput v-model="draft.base_url" label="Base URL" monospace :error="draftErrors.base_url" />
          <div class="grid-2">
            <div class="stack" style="gap: var(--space-1)">
              <span class="field-label">Default model</span>
              <select
                v-if="modelOptions.length"
                v-model="draft.default_model"
                class="model-select mono"
              >
                <option v-for="m in modelOptions" :key="m" :value="m">{{ m }}</option>
              </select>
              <BaseInput v-else v-model="draft.default_model" monospace :error="draftErrors.default_model" />
            </div>
            <BaseInput
              v-model="draft.api_key"
              label="API key"
              type="password"
              placeholder="Leave blank to keep current key"
            />
          </div>
          <div class="row" style="flex-wrap: wrap">
            <BaseButton size="sm" :loading="testing[draft.id]" @click="testConnection(draft.id)">Test connection &amp; load models</BaseButton>
          </div>
          <div class="row">
            <BaseButton variant="primary" size="sm" :loading="saving" @click="saveDraft">Save changes</BaseButton>
            <BaseButton size="sm" @click="cancelEdit">Cancel</BaseButton>
          </div>
        </template>
      </BaseCard>

      <!-- Memory models (embeddings + reranker, owner-only) -->
      <template v-if="auth.isOwner">
      <div>
        <h3 class="section-title">Memory models</h3>
        <p class="muted" style="margin: 2px 0 0">Embedding and reranking models used by Memory search.</p>
      </div>
      <BaseCard class="stack">
        <div class="row-between">
          <div>
            <strong>Embeddings (vector index)</strong>
            <p class="muted" style="margin: 2px 0 0">
              Remote oMLX / OpenAI-compatible <code>/v1/embeddings</code> model used by Memory search.
            </p>
          </div>
          <div v-if="vectorState" class="row">
            <BaseBadge tone="online">{{ vectorState.model_name }}</BaseBadge>
            <BaseBadge tone="neutral">{{ vectorState.dimensions }}d · {{ vectorState.total_vectors }} vectors</BaseBadge>
          </div>
        </div>
        <div class="grid-3 grid-3--weighted">
          <BaseInput v-model="embBaseUrl" label="Base URL" placeholder="http://192.168.0.8:8000/v1" monospace />
          <BaseInput v-model="embModel" label="Model" placeholder="BAAI/bge-m3" monospace />
          <BaseInput v-model="embDims" label="Dimensions" placeholder="1024" monospace />
        </div>
        <div class="row">
          <BaseButton variant="primary" size="sm" :loading="savingEmb" @click="saveEmbeddingConfig(false)">Save</BaseButton>
          <BaseButton size="sm" :loading="savingEmb" @click="saveEmbeddingConfig(true)">Save &amp; rebuild vectors</BaseButton>
        </div>
      </BaseCard>

      <BaseCard class="stack">
        <div class="row-between">
          <div>
            <strong>Neural reranker (opt-in)</strong>
            <p class="muted" style="margin: 2px 0 0">
              Cross-encoder reranking via <code>POST /v1/rerank</code> over top-K hybrid hits. Falls back to RRF if unreachable.
            </p>
          </div>
          <div v-if="rerankState" class="row">
            <BaseBadge :tone="rerankState.enabled ? 'online' : 'offline'">
              {{ rerankState.enabled ? 'Enabled' : 'Disabled' }}
            </BaseBadge>
            <BaseBadge tone="neutral">top-{{ rerankState.top_k }}</BaseBadge>
          </div>
        </div>
        <label class="toggle-check">
          <input v-model="rerankEnabled" type="checkbox" data-testid="reranker-enabled-toggle" />
          <span>Enable neural reranking for Memory search</span>
        </label>
        <div class="grid-3">
          <BaseInput v-model="rerankBaseUrl" label="Base URL" placeholder="http://192.168.0.8:8000/v1" monospace />
          <BaseInput v-model="rerankModel" label="Model" placeholder="BAAI/bge-reranker-v2-m3" monospace />
          <BaseInput v-model="rerankTopK" label="Top-K" placeholder="20" monospace />
        </div>
        <div class="row">
          <BaseButton variant="primary" size="sm" :loading="savingRerank" data-testid="save-reranker-btn" @click="saveRerankerConfig">
            Save
          </BaseButton>
        </div>
      </BaseCard>

      <div>
        <h3 class="section-title">Voice models</h3>
        <p class="muted" style="margin: 2px 0 0">OpenAI-compatible TTS/STT endpoint (e.g. Kokoro-82M on oMLX). Mobile auto-detects these settings.</p>
      </div>
      <BaseCard class="stack" data-testid="audio-config-card">
        <div class="row-between">
          <div>
            <strong>Speech synthesis (Hub TTS)</strong>
            <p class="muted" style="margin: 2px 0 0">
              Select an existing LLM endpoint (like your oMLX Mac mini) or override with a custom base URL.
            </p>
          </div>
          <div v-if="audioState" class="row">
            <BaseBadge tone="online">{{ audioState.tts_model }}</BaseBadge>
            <BaseBadge tone="neutral">{{ audioState.tts_format.toUpperCase() }} · {{ audioState.source }}</BaseBadge>
          </div>
        </div>
        <div class="grid-3">
          <label class="field">
            <span class="field-label">Endpoint</span>
            <select v-model="audioEndpointId" class="input" data-testid="audio-endpoint-select">
              <option value="">Default (.env / Custom URL)</option>
              <option v-for="ep in endpoints" :key="ep.id" :value="ep.id">
                {{ ep.display_name }} ({{ ep.base_url }})
              </option>
            </select>
          </label>
          <BaseInput
            v-model="audioBaseUrl"
            label="Custom Base URL (fallback)"
            placeholder="http://192.168.0.8:8000/v1"
            :disabled="!!audioEndpointId"
            monospace
          />
          <BaseInput v-model="audioTtsModel" label="TTS Model" placeholder="mlx-community/Kokoro-82M-bf16" monospace />
        </div>
        <div class="grid-3">
          <label class="field">
            <span class="field-label">Default Voice</span>
            <select v-model="audioTtsVoice" class="input" data-testid="audio-voice-select">
              <option v-for="v in kokoroVoices" :key="v.id" :value="v.id">{{ v.label }}</option>
            </select>
          </label>
          <label class="field">
            <span class="field-label">Audio Format</span>
            <select v-model="audioTtsFormat" class="input" data-testid="audio-format-select">
              <option value="mp3">mp3</option>
              <option value="wav">wav</option>
              <option value="opus">opus</option>
              <option value="aac">aac</option>
            </select>
          </label>
          <BaseInput v-model="audioSttModel" label="STT Model (optional)" placeholder="whisper-large-v3-turbo" monospace />
        </div>
        <div class="row">
          <BaseButton variant="primary" size="sm" :loading="savingAudio" data-testid="save-audio-btn" @click="saveAudioConfig">
            Save
          </BaseButton>
          <BaseButton variant="secondary" size="sm" :loading="testingAudio" data-testid="test-audio-btn" @click="testAudioTts">
            Test Voice
          </BaseButton>
        </div>
      </BaseCard>
      </template>
    </div>

    <div v-else-if="activeTab === 'people'" class="stack" data-testid="people-panel">
      <BaseCard class="stack" data-testid="my-profile-panel">
        <div>
          <h3 class="section-title">My Profile &amp; Personality</h3>
          <p class="muted">
            Curate your details and <code>personality.md</code> on disk — Butler uses this to personalize responses for you.
          </p>
        </div>
        <div class="grid-3">
          <BaseInput v-model="myProfile.display_name" label="Display Name" placeholder="Alex" />
          <BaseInput v-model="myProfile.email" label="Email" placeholder="alex@example.com" />
          <BaseInput v-model="myProfile.dob" label="Date of Birth" placeholder="1990-05-14" />
        </div>
        <div class="grid-3">
          <BaseInput v-model="myProfile.relationship_label" label="Family Role" placeholder="Father / Mother / Student" />
          <BaseInput v-model="myProfile.school_or_work" label="School / Class / Work" placeholder="Grade 5 · Oakridge" />
          <BaseInput v-model="myProfile.avatar_color" label="Avatar Color" placeholder="#38bdf8" monospace />
        </div>
        <div class="grid-3">
          <BaseInput v-model="myProfile.notes" label="Notes" placeholder="Allergies, preferred calendar, routines..." />
          <BaseInput v-model="myProfile.telegram_user_id" label="Telegram User ID" placeholder="123456789" monospace />
          <label class="stack" style="gap: 4px">
            <span class="field-label">3D Avatar Style</span>
            <select v-model="myProfile.avatar_style" class="model-select">
              <option value="neutral">Neutral</option>
              <option value="male">Male</option>
              <option value="female">Female</option>
            </select>
          </label>
        </div>
        <div class="row-between">
          <span class="muted">Personality (personality.md) is managed in the dedicated Souls page.</span>
          <BaseButton size="sm" @click="$router.push('/souls')">
            Edit Personality in Souls →
          </BaseButton>
        </div>
        <div class="row">
          <BaseButton variant="primary" size="sm" :loading="savingMyProfile" @click="saveMyProfile">
            Save Profile
          </BaseButton>
        </div>
      </BaseCard>

      <BaseCard v-if="!auth.isOwner" class="stack">
        <div>
          <h3 class="section-title">Change Password</h3>
          <p class="muted">Changing your password signs out all of your active devices.</p>
        </div>
        <div class="grid-2">
          <BaseInput v-model="passwordForm.current_password" label="Current Password" type="password" />
          <BaseInput v-model="passwordForm.new_password" label="New Password (min 4 chars)" type="password" />
        </div>
        <div class="row">
          <BaseButton variant="primary" size="sm" :loading="changingPassword" @click="changeMyPassword">
            Update Password
          </BaseButton>
        </div>
      </BaseCard>
      <BaseCard v-if="auth.isOwner" class="stack">
        <div>
          <h3 class="section-title">Household Person Accounts</h3>
          <p class="muted">
            Adults see all shared and adult data; Children see only shared family data and their own.
          </p>
        </div>

        <div class="stack" data-testid="people-list">
          <div v-for="u in users" :key="u.id" class="row-between" style="padding: 8px 0; border-bottom: 1px solid var(--border-subtle)">
            <div class="stack" style="gap: 4px">
              <div class="row">
                <span :style="{ width: '10px', height: '10px', borderRadius: '50%', background: u.avatar_color || '#38bdf8', display: 'inline-block' }" />
                <strong>{{ u.display_name }}</strong>
                <code class="muted">@{{ u.username }}</code>
                <BaseBadge :tone="u.role === 'owner' ? 'online' : u.role === 'adult' ? 'neutral' : 'approval'">
                  {{ u.role }}
                </BaseBadge>
                <BaseBadge v-if="u.relationship_label" tone="neutral">{{ u.relationship_label }}</BaseBadge>
                <BaseBadge v-if="!u.is_active" tone="offline">inactive</BaseBadge>
              </div>
              <div v-if="(u.relationships?.length ?? 0) > 0 || u.school_or_work || u.email" class="row muted" style="font-size: 12px; gap: 8px">
                <span v-if="u.school_or_work">{{ u.school_or_work }}</span>
                <span v-if="u.email">{{ u.email }}</span>
                <span v-for="rel in u.relationships" :key="rel.id">
                  · {{ rel.relation_type }} {{ rel.related_display_name }}
                </span>
              </div>
            </div>
            <div class="row">
              <BaseButton variant="ghost" size="sm" @click="openEditPerson(u)">
                Profile &amp; Relations
              </BaseButton>
              <BaseButton v-if="u.is_active" variant="ghost" size="sm" @click="generateUserQr(u)">
                Pair Device
              </BaseButton>
              <BaseButton
                v-if="u.id !== 'usr_primary'"
                variant="ghost"
                size="sm"
                @click="toggleUserActive(u)"
              >
                {{ u.is_active ? 'Deactivate' : 'Activate' }}
              </BaseButton>
            </div>
          </div>
        </div>

        <div v-if="pairPreview" class="stack" style="padding: 12px; border: 1px solid var(--border-subtle); border-radius: var(--radius-sm); align-items: center">
          <div class="row-between" style="width: 100%">
            <strong>Device Pairing Code for {{ pairPreview.display_name }} (60s)</strong>
            <BaseButton variant="ghost" size="sm" @click="pairPreview = null">Dismiss</BaseButton>
          </div>
          <img
            v-if="pairPreview.qr_data_url"
            :src="pairPreview.qr_data_url"
            alt="User pairing QR code"
            style="width: 180px; height: 180px; background: #fff; padding: 6px; border-radius: 6px"
          />
          <code style="word-break: break-all">{{ JSON.stringify({ base_url: pairPreview.base_url, pair_code: pairPreview.pair_code }) }}</code>
        </div>
      </BaseCard>

      <BaseCard v-if="editingPerson" class="stack" data-testid="edit-person-card">
        <div class="row-between">
          <h3 class="section-title">Edit {{ editingPerson.display_name }}</h3>
          <BaseButton variant="ghost" size="sm" @click="editingPerson = null">Close</BaseButton>
        </div>
        <div class="grid-3">
          <BaseInput v-model="editPersonForm.display_name" label="Display Name" />
          <BaseInput v-model="editPersonForm.email" label="Email" />
          <BaseInput v-model="editPersonForm.dob" label="DOB" placeholder="YYYY-MM-DD" />
        </div>
        <div class="grid-3">
          <BaseInput v-model="editPersonForm.relationship_label" label="Family Role" placeholder="Father / Daughter" />
          <BaseInput v-model="editPersonForm.school_or_work" label="School / Class / Work" />
          <BaseInput v-model="editPersonForm.avatar_color" label="Avatar Color" monospace />
        </div>
        <div class="grid-2">
          <BaseInput v-model="editPersonForm.notes" label="Notes" />
          <label class="stack" style="gap: 4px">
            <span class="field-label">3D Avatar Style</span>
            <select v-model="editPersonForm.avatar_style" class="model-select">
              <option value="neutral">Neutral</option>
              <option value="male">Male</option>
              <option value="female">Female</option>
            </select>
          </label>
        </div>
        <div class="grid-3">
          <BaseInput v-model="editPersonForm.telegram_user_id" label="Telegram User ID" placeholder="123456789" monospace />
          <label v-if="editingPerson.id !== 'usr_primary'" class="stack" style="gap: 4px">
            <span class="field-label">Account Role</span>
            <select v-model="editPersonForm.role" class="model-select">
              <option value="adult">adult</option>
              <option value="child">child</option>
            </select>
          </label>
          <BaseInput
            v-if="editingPerson.id !== 'usr_primary'"
            v-model="editPersonForm.password"
            label="Reset Password (optional)"
            type="password"
            placeholder="Leave blank to keep"
          />
        </div>
        <label class="stack">
          <span class="muted">personality.md</span>
          <textarea v-model="editPersonPersonality" class="model-select" rows="6" style="width: 100%; font-family: monospace" />
        </label>
        <div class="row">
          <BaseButton variant="primary" size="sm" :loading="savingPerson" @click="saveEditedPerson">
            Save Profile &amp; Personality
          </BaseButton>
        </div>

        <div class="stack" style="padding-top: 8px; border-top: 1px solid var(--border-subtle)">
          <strong>Relationships</strong>
          <div class="row" style="flex-wrap: wrap; gap: 8px">
            <span v-for="rel in editingPerson.relationships ?? []" :key="rel.id" class="row" style="gap: 4px">
              <BaseBadge tone="neutral">{{ rel.relation_type }} {{ rel.related_display_name }}</BaseBadge>
              <BaseButton variant="ghost" size="sm" @click="removeRelationship(editingPerson.id, rel.id)">×</BaseButton>
            </span>
          </div>
          <div class="row">
            <select v-model="newRelType" class="model-select" style="min-width: 140px">
              <option value="parent_of">parent_of</option>
              <option value="child_of">child_of</option>
              <option value="spouse_of">spouse_of</option>
              <option value="sibling_of">sibling_of</option>
            </select>
            <select v-model="newRelTargetId" class="model-select" style="min-width: 160px">
              <option v-for="other in users.filter((x) => x.id !== editingPerson?.id)" :key="other.id" :value="other.id">
                {{ other.display_name }}
              </option>
            </select>
            <BaseButton variant="ghost" size="sm" @click="addRelationship">Add Relation</BaseButton>
          </div>
        </div>
      </BaseCard>

      <BaseCard class="stack">
        <h3 class="section-title">Add Person</h3>
        <div class="grid-3">
          <BaseInput v-model="newUser.display_name" label="Display Name" placeholder="Sam" />
          <BaseInput v-model="newUser.username" label="Username" placeholder="sam" monospace />
          <BaseInput v-model="newUser.password" label="Password" type="password" placeholder="••••••" />
        </div>
        <div class="grid-3">
          <BaseInput v-model="newUser.relationship_label" label="Family Role" placeholder="Mother / Son" />
          <BaseInput v-model="newUser.school_or_work" label="School / Class / Work" placeholder="Grade 4" />
          <BaseInput v-model="newUser.dob" label="DOB" placeholder="2016-08-20" />
        </div>
        <div class="row-between" style="align-items: flex-end">
          <BaseSelect
            v-model="newUser.role"
            label="Role"
            :options="[
              { value: 'adult', label: 'Adult (sees all household data)' },
              { value: 'child', label: 'Child (shared + own data only)' },
            ]"
          />
          <BaseButton variant="primary" size="sm" :loading="creatingUser" @click="createUser">
            Create Account
          </BaseButton>
        </div>
      </BaseCard>
    </div>

    <BaseModal
      :open="Boolean(applyAllTarget)"
      title="Apply Model to All Agents"
      destructive
      @close="applyAllTarget = null"
    >
      <p v-if="applyAllTarget" class="muted">
        Set <strong>{{ applyAllTarget.display_name }}</strong>
        (<code class="mono">{{ applyAllTarget.default_model }}</code>) as the active model for
        <strong>all</strong> LLM-backed agents (Butler, specialist bots, and minions)? Online bots
        will be restarted immediately.
      </p>
      <template #footer>
        <BaseButton variant="ghost" size="sm" @click="applyAllTarget = null">Cancel</BaseButton>
        <BaseButton variant="danger" size="sm" @click="confirmApplyToAll">
          Apply &amp; Restart Online Bots
        </BaseButton>
      </template>
    </BaseModal>

    <BaseModal
      :open="budgetModalEp !== null"
      :title="`Token & Tool Budget · ${budgetModalEp?.display_name ?? ''}`"
      @close="budgetModalEp = null"
    >
      <div class="stack" style="gap: var(--space-3)">
        <div class="row" style="flex-wrap: wrap; gap: var(--space-2)">
          <BaseButton size="sm" @click="applyBudgetPreset(TINY_8K_BUDGET)">Tiny 8K (Default)</BaseButton>
          <BaseButton size="sm" @click="applyBudgetPreset(MEDIUM_32K_BUDGET)">Medium 32K</BaseButton>
          <BaseButton size="sm" @click="applyBudgetPreset(LARGE_128K_BUDGET)">Large 128K</BaseButton>
        </div>

        <div class="budget-section-label">Context &amp; Compaction</div>
        <div class="grid-2">
          <BaseInput
            :model-value="String(budgetForm.context_window ?? '')"
            type="number"
            label="Context Window (tokens)"
            monospace
            @update:model-value="budgetForm.context_window = $event"
          />
          <BaseInput
            :model-value="String(budgetForm.compact_ratio)"
            type="number"
            step="0.05"
            label="Auto-compact Ratio (0.3–0.95)"
            monospace
            @update:model-value="budgetForm.compact_ratio = Number($event)"
          />
          <BaseInput
            :model-value="String(budgetForm.max_summary_chars)"
            type="number"
            label="Max Summary Chars"
            monospace
            @update:model-value="budgetForm.max_summary_chars = Number($event)"
          />
          <BaseInput
            :model-value="String(budgetForm.prior_tool_max_chars)"
            type="number"
            label="Prior-Turn Tool Chars"
            monospace
            @update:model-value="budgetForm.prior_tool_max_chars = Number($event)"
          />
        </div>

        <div class="budget-section-label">MCP Tool Budget &amp; Deferred Search</div>
        <div class="grid-2">
          <BaseInput
            :model-value="String(budgetForm.max_tool_result_chars)"
            type="number"
            label="Max Inline Tool Result (chars)"
            monospace
            @update:model-value="budgetForm.max_tool_result_chars = Number($event)"
          />
          <BaseInput
            :model-value="String(budgetForm.tool_preview_chars)"
            type="number"
            label="Scratchpad Preview (chars)"
            monospace
            @update:model-value="budgetForm.tool_preview_chars = Number($event)"
          />
          <BaseInput
            :model-value="String(budgetForm.deferred_tool_threshold)"
            type="number"
            label="Deferred Tool Threshold"
            monospace
            @update:model-value="budgetForm.deferred_tool_threshold = Number($event)"
          />
          <BaseInput
            :model-value="String(budgetForm.deferred_schema_bytes)"
            type="number"
            label="Deferred Schema Bytes"
            monospace
            @update:model-value="budgetForm.deferred_schema_bytes = Number($event)"
          />
          <BaseInput
            :model-value="String(budgetForm.tool_desc_max_len)"
            type="number"
            label="Tool Description Max Len"
            monospace
            @update:model-value="budgetForm.tool_desc_max_len = Number($event)"
          />
        </div>

        <div class="budget-section-label">Execution &amp; Timeouts</div>
        <div class="grid-2">
          <BaseInput
            :model-value="String(budgetForm.tool_timeout_sec)"
            type="number"
            label="MCP Tool Timeout (sec)"
            monospace
            @update:model-value="budgetForm.tool_timeout_sec = Number($event)"
          />
          <BaseInput
            :model-value="String(budgetForm.max_iterations_override ?? '')"
            type="number"
            label="Max Iterations (blank = agent default)"
            monospace
            @update:model-value="budgetForm.max_iterations_override = $event"
          />
        </div>
      </div>

      <template #footer>
        <BaseButton variant="ghost" size="sm" @click="applyBudgetPreset(TINY_8K_BUDGET)">
          Reset defaults
        </BaseButton>
        <BaseButton variant="ghost" size="sm" @click="budgetModalEp = null">Cancel</BaseButton>
        <BaseButton variant="primary" size="sm" :loading="savingBudget" @click="saveBudget">
          Save budget
        </BaseButton>
      </template>
    </BaseModal>
  </div>
</template>

<style scoped>
.section-title {
  margin: 0;
  font-size: var(--text-base);
}
.model-select {
  min-width: 240px;
  height: 32px;
  padding: 0 28px 0 10px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  background-color: var(--bg-canvas);
  color: var(--text-primary);
  font-size: var(--text-sm);
  transition: border-color var(--transition-fast);
}
.model-select:focus {
  outline: none;
  border-color: var(--accent-primary);
}
.toggle-check {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--text-sm);
  color: var(--text-primary);
  cursor: pointer;
}
.grid-3 {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--space-3);
}
.grid-3--weighted {
  grid-template-columns: 1.4fr 1fr 0.6fr;
}
@media (max-width: 900px) {
  .grid-3,
  .grid-3--weighted {
    grid-template-columns: 1fr;
  }
}
</style>

<!-- Token & Tool Budget Modal -->
<style scoped>
.budget-section-label {
  font-family: var(--font-mono);
  font-size: 10.5px;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--text-secondary);
  margin-top: var(--space-2);
}
</style>
