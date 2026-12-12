<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import { useRoute } from 'vue-router';
import {
  History,
  Map as MapIcon,
  MessageSquare,
  RefreshCw,
  RotateCcw,
  Save,
  Send,
  Sparkles,
  Check,
} from 'lucide-vue-next';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import BaseCard from '@/components/base/BaseCard.vue';
import BaseModal from '@/components/base/BaseModal.vue';
import { useApi } from '@/composables/useApi';
import { useUiStore } from '@/stores/ui';

interface SoulItem {
  id: string;
  name: string;
  group: 'master' | 'town_planner' | 'bots' | 'minions' | 'scouts' | 'people';
  kind: string;
  is_person: boolean;
  summary: string;
  prompt_md?: string;
  content: string;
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

const items = ref<SoulItem[]>([]);
const loading = ref(true);
const selectedId = ref<string>('');
const draftContent = ref('');
const saving = ref(false);
const generating = ref(false);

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

const groupedItems = computed(() =>
  groupOrder
    .map((g) => ({
      ...g,
      items: items.value.filter((i) => i.group === g.key),
    }))
    .filter((g) => g.items.length > 0),
);

function selectItem(item: SoulItem) {
  selectedId.value = item.id;
  draftContent.value = item.content || '';
}

async function loadSouls() {
  loading.value = true;
  try {
    const [soulsRes, regRes] = await Promise.all([
      request<{ items: SoulItem[] }>('/api/v1/souls'),
      request<{ places: TownPlace[] }>('/api/v1/town/registry'),
    ]);
    items.value = soulsRes.items ?? [];
    townPlaces.value = regRes.places ?? [];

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
    const url = cur.is_person
      ? `/api/v1/souls/person/${encodeURIComponent(cur.id)}`
      : `/api/v1/souls/agent/${encodeURIComponent(cur.id)}`;
    const res = await request<{ content: string; traits?: SoulItem['traits'] }>(url, {
      method: 'PUT',
      body: JSON.stringify({ content: draftContent.value }),
    });
    cur.content = res.content;
    if (res.traits) cur.traits = res.traits;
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
    draftContent.value = res.content;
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
  draftContent.value = content;
  ui.showToast('Applied Town Planner draft to editor (click Save to persist)', 'info');
}

onMounted(() => void loadSouls());
</script>

<template>
  <div class="souls-page stack">
    <div class="page-header">
      <div>
        <div class="row">
          <h1 class="page-header-title">Souls &amp; Town Planner</h1>
          <BaseBadge tone="working">{{ items.length }} Residents</BaseBadge>
        </div>
        <p class="page-header-sub">
          Single home for all <code>soul.md</code> &amp; <code>personality.md</code> files, powered by
          your isolated Town Planner.
        </p>
      </div>
      <div class="row">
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

    <div class="souls-grid">
      <!-- LEFT: RESIDENT LIST -->
      <BaseCard class="roster-card" padding="sm">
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
          </button>
        </div>
      </BaseCard>

      <!-- CENTER: SOUL / PERSONALITY EDITOR -->
      <BaseCard v-if="selectedItem" class="editor-card stack">
        <div class="row-between">
          <div>
            <div class="row">
              <strong class="editor-title">{{ selectedItem.name }}</strong>
              <BaseBadge tone="neutral">{{ selectedItem.kind }}</BaseBadge>
            </div>
            <div v-if="selectedItem.summary" class="muted-sm">{{ selectedItem.summary }}</div>
            <div class="muted-sm">
              {{ selectedItem.is_person ? 'data/users/' + selectedItem.id + '/personality.md' : 'soul.md' }}
            </div>
          </div>
          <div class="row">
            <BaseButton size="sm" @click="openVersionHistory">
              <History :size="13" />
              History
            </BaseButton>
            <BaseButton size="sm" :loading="generating" @click="generateWithPlanner">
              <Sparkles :size="13" />
              Generate with Town Planner
            </BaseButton>
            <BaseButton variant="primary" size="sm" :loading="saving" @click="saveCurrent">
              <Save :size="13" />
              Save
            </BaseButton>
          </div>
        </div>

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

        <details v-if="!selectedItem.is_person && selectedItem.prompt_md" class="prompt-preview">
          <summary class="muted-sm">Configured prompt.md (read-only)</summary>
          <pre class="mono prompt-pre">{{ selectedItem.prompt_md }}</pre>
        </details>

        <textarea
          v-model="draftContent"
          class="soul-textarea mono"
          placeholder="Write soul.md or click 'Generate with Town Planner'..."
        />
      </BaseCard>

      <!-- RIGHT: EXCLUSIVE TOWN PLANNER CHAT -->
      <BaseCard class="chat-card stack">
        <div class="row-between">
          <div class="row">
            <MessageSquare :size="15" />
            <strong>Town Planner Chat</strong>
          </div>
          <BaseBadge tone="online">Town Planning Office</BaseBadge>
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
    </div>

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
  </div>
</template>

<style scoped>
.souls-page {
  height: calc(100vh - 84px);
  min-height: 540px;
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.souls-grid {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: 220px 1fr 360px;
  gap: var(--space-3);
  align-items: stretch;
}

@media (max-width: 1100px) {
  .souls-page {
    height: auto;
  }
  .souls-grid {
    grid-template-columns: 1fr;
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
  background: var(--bg-elevated);
  border-color: var(--accent);
  font-weight: 600;
}

.accent-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
}

.roster-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.editor-title {
  font-size: var(--text-md);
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
  background: var(--accent-soft, rgba(56, 189, 248, 0.14));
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
</style>
