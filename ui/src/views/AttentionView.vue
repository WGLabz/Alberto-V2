<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import {
  Archive,
  Bell,
  Check,
  CheckCheck,
  MessageSquare,
  Pin,
  PinOff,
  RefreshCw,
  Trash2,
} from 'lucide-vue-next';
import BaseBadge from '@/components/base/BaseBadge.vue';
import BaseButton from '@/components/base/BaseButton.vue';
import { useApi } from '@/composables/useApi';
import { useVillageWs } from '@/composables/useVillageWs';
import { useUiStore } from '@/stores/ui';

interface AttentionItem {
  id: string;
  source_type: 'scout' | 'schedule' | 'agent' | 'system';
  source_id: string;
  source_name: string;
  title: string;
  summary: string;
  details_md: string;
  details_html: string;
  severity: 'info' | 'warning' | 'urgent';
  status: 'unread' | 'read' | 'archived';
  pinned: boolean;
  metadata?: {
    queried_bots?: string[];
    run_id?: string;
    thinking_mode?: string;
  };
  created_at: string;
  read_at?: string | null;
}

const { request } = useApi();
const router = useRouter();
const ui = useUiStore();
const ws = useVillageWs();

const activeTab = ref<'unread' | 'all' | 'archived'>('unread');
const items = ref<AttentionItem[]>([]);
const selectedId = ref<string | null>(null);
const loading = ref(true);

const selected = computed<AttentionItem | null>(
  () => items.value.find((i) => i.id === selectedId.value) ?? items.value[0] ?? null,
);

function severityTone(sev: string): 'danger' | 'approval' | 'working' {
  if (sev === 'urgent') return 'danger';
  if (sev === 'warning') return 'approval';
  return 'working';
}

function formatTime(iso?: string | null): string {
  if (!iso) return '';
  try {
    return new Date(iso).toLocaleString(undefined, {
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return iso;
  }
}

async function loadItems() {
  loading.value = true;
  try {
    const res = await request<{ items: AttentionItem[]; unread_count: number }>(
      `/api/v1/attention?status=${activeTab.value}&limit=80`,
    );
    items.value = res.items ?? [];
    ui.setUnreadAttentionCount(res.unread_count ?? 0);
    if (selectedId.value && !items.value.some((x) => x.id === selectedId.value)) {
      selectedId.value = items.value[0]?.id ?? null;
    } else if (!selectedId.value && items.value.length > 0) {
      selectedId.value = items.value[0].id;
    }
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  } finally {
    loading.value = false;
  }
}

async function selectItem(item: AttentionItem) {
  selectedId.value = item.id;
  if (item.status === 'unread') {
    try {
      const updated = await request<AttentionItem>(
        `/api/v1/attention/${encodeURIComponent(item.id)}/read`,
        { method: 'POST' },
      );
      const idx = items.value.findIndex((x) => x.id === item.id);
      if (idx >= 0) items.value[idx] = updated;
      ui.setUnreadAttentionCount(Math.max(0, ui.unreadAttentionCount - 1));
    } catch {
      // Non-fatal
    }
  }
}

async function markAllRead() {
  try {
    await request('/api/v1/attention/read-all', { method: 'POST' });
    ui.setUnreadAttentionCount(0);
    ui.showToast('All briefings marked read', 'success');
    await loadItems();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function togglePin(item: AttentionItem) {
  try {
    const updated = await request<AttentionItem>(
      `/api/v1/attention/${encodeURIComponent(item.id)}/pin`,
      {
        method: 'POST',
        body: JSON.stringify({ pinned: !item.pinned }),
      },
    );
    const idx = items.value.findIndex((x) => x.id === item.id);
    if (idx >= 0) items.value[idx] = updated;
    ui.showToast(updated.pinned ? 'Briefing pinned' : 'Briefing unpinned', 'info');
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function archiveItem(item: AttentionItem) {
  try {
    await request(`/api/v1/attention/${encodeURIComponent(item.id)}/archive`, {
      method: 'POST',
    });
    ui.showToast('Briefing archived', 'info');
    await loadItems();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

async function deleteItem(item: AttentionItem) {
  try {
    await request(`/api/v1/attention/${encodeURIComponent(item.id)}`, {
      method: 'DELETE',
    });
    ui.showToast('Briefing deleted', 'info');
    await loadItems();
  } catch (err) {
    ui.showToast((err as Error).message, 'danger');
  }
}

function followUpInChat(item: AttentionItem) {
  const seed = `Regarding my "${item.title}" briefing from ${item.source_name}: ${item.summary}`;
  void router.push({ name: 'village', query: { prompt: seed } });
}

watch(activeTab, () => {
  selectedId.value = null;
  void loadItems();
});

watch(
  () => ws.events.value[0],
  (ev) => {
    if (ev?.type === 'attention.created') {
      void loadItems();
    }
  },
);

onMounted(() => void loadItems());
</script>

<template>
  <div class="attention-page">
    <div class="page-head">
      <div class="head-left">
        <div class="seg-tabs" role="tablist">
          <button
            type="button"
            class="seg-tab"
            :class="{ active: activeTab === 'unread' }"
            @click="activeTab = 'unread'"
          >
            Unread
            <span v-if="ui.unreadAttentionCount > 0" class="tab-cnt mono">
              {{ ui.unreadAttentionCount }}
            </span>
          </button>
          <button
            type="button"
            class="seg-tab"
            :class="{ active: activeTab === 'all' }"
            @click="activeTab = 'all'"
          >
            All
          </button>
          <button
            type="button"
            class="seg-tab"
            :class="{ active: activeTab === 'archived' }"
            @click="activeTab = 'archived'"
          >
            Archived
          </button>
        </div>
      </div>
      <div class="head-actions">
        <BaseButton
          v-if="ui.unreadAttentionCount > 0"
          variant="ghost"
          size="sm"
          @click="markAllRead"
        >
          <CheckCheck :size="14" /> Mark all read
        </BaseButton>
        <BaseButton variant="secondary" size="sm" :disabled="loading" @click="loadItems">
          <RefreshCw :size="14" /> Refresh
        </BaseButton>
      </div>
    </div>

    <div v-if="loading && items.length === 0" class="empty-state">
      Loading Attention Hub…
    </div>

    <div v-else-if="items.length === 0" class="empty-state">
      <Bell :size="26" class="empty-ico" />
      <p class="empty-title">
        {{ activeTab === 'unread' ? 'All caught up' : 'No briefings here yet' }}
      </p>
      <p class="empty-sub">
        Scout briefings (Critical Emails, Morning Calendar, Weather) and alerts will appear here.
      </p>
    </div>

    <div v-else class="attention-split">
      <aside class="briefing-list">
        <button
          v-for="item in items"
          :key="item.id"
          type="button"
          class="briefing-card"
          :class="{
            active: selected?.id === item.id,
            unread: item.status === 'unread',
          }"
          @click="selectItem(item)"
        >
          <div class="bc-top">
            <BaseBadge :tone="severityTone(item.severity)">{{ item.severity }}</BaseBadge>
            <span class="bc-source">{{ item.source_name }}</span>
            <Pin v-if="item.pinned" :size="12" class="pin-ico" />
            <span class="bc-time mono">{{ formatTime(item.created_at) }}</span>
          </div>
          <div class="bc-title">{{ item.title }}</div>
          <div class="bc-summary">{{ item.summary }}</div>
        </button>
      </aside>

      <section v-if="selected" class="briefing-detail">
        <header class="detail-head">
          <div>
            <div class="detail-meta">
              <BaseBadge :tone="severityTone(selected.severity)">{{ selected.severity }}</BaseBadge>
              <BaseBadge tone="neutral">{{ selected.source_name }}</BaseBadge>
              <BaseBadge
                v-for="bot in selected.metadata?.queried_bots ?? []"
                :key="bot"
                tone="neutral"
              >
                {{ bot }}
              </BaseBadge>
              <span class="mono detail-time">{{ formatTime(selected.created_at) }}</span>
            </div>
            <h2 class="detail-title">{{ selected.title }}</h2>
          </div>

          <div class="detail-actions">
            <BaseButton size="sm" variant="primary" @click="followUpInChat(selected)">
              <MessageSquare :size="14" /> Follow up in Chat
            </BaseButton>
            <BaseButton
              size="sm"
              variant="secondary"
              :title="selected.pinned ? 'Unpin briefing' : 'Pin briefing'"
              @click="togglePin(selected)"
            >
              <PinOff v-if="selected.pinned" :size="14" />
              <Pin v-else :size="14" />
            </BaseButton>
            <BaseButton
              v-if="selected.status === 'unread'"
              size="sm"
              variant="secondary"
              title="Mark as read"
              @click="selectItem(selected)"
            >
              <Check :size="14" />
            </BaseButton>
            <BaseButton
              v-if="selected.status !== 'archived'"
              size="sm"
              variant="secondary"
              title="Archive"
              @click="archiveItem(selected)"
            >
              <Archive :size="14" />
            </BaseButton>
            <BaseButton
              size="sm"
              variant="ghost"
              title="Delete"
              @click="deleteItem(selected)"
            >
              <Trash2 :size="14" />
            </BaseButton>
          </div>
        </header>

        <div class="detail-summary-callout">
          {{ selected.summary }}
        </div>

        <!-- Sanitized HTML produced by OOB briefing-minion -->
        <div
          v-if="selected.details_html"
          class="briefing-html"
          v-html="selected.details_html"
        />
        <pre v-else class="briefing-fallback">{{ selected.details_md || selected.summary }}</pre>
      </section>
    </div>
  </div>
</template>

<style scoped>
.attention-page {
  display: flex;
  flex-direction: column;
  height: calc(100vh - 48px);
  padding: 16px 20px;
  gap: 14px;
  overflow: hidden;
}
.page-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.head-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}
.seg-tabs {
  display: inline-flex;
  padding: 3px;
  border-radius: var(--radius-md);
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  gap: 2px;
}
.seg-tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 12px;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-secondary);
  font-size: var(--text-xs);
  font-weight: 500;
  cursor: pointer;
}
.seg-tab.active {
  background: var(--bg-surface);
  color: var(--text-primary);
  box-shadow: var(--shadow-sm);
}
.tab-cnt {
  padding: 1px 6px;
  border-radius: var(--radius-full);
  background: var(--accent-soft);
  color: var(--accent-primary);
  font-size: 11px;
  font-weight: 600;
}
.empty-state {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  color: var(--text-secondary);
  text-align: center;
}
.empty-ico {
  opacity: 0.45;
}
.empty-title {
  margin: 0;
  font-size: var(--text-base);
  font-weight: 600;
  color: var(--text-primary);
}
.empty-sub {
  margin: 0;
  max-width: 380px;
  font-size: var(--text-sm);
}
.attention-split {
  flex: 1;
  display: grid;
  grid-template-columns: 340px 1fr;
  gap: 14px;
  min-height: 0;
}
.briefing-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  overflow-y: auto;
  padding-right: 4px;
}
.briefing-card {
  text-align: left;
  padding: 12px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-primary);
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: 6px;
  transition: border-color var(--transition-fast), background var(--transition-fast);
}
.briefing-card:hover {
  border-color: var(--border-strong);
  background: var(--bg-elevated);
}
.briefing-card.active {
  border-color: color-mix(in srgb, var(--accent-primary) 60%, var(--border-subtle));
  background: var(--bg-elevated);
}
.briefing-card.unread {
  border-left: 3px solid var(--accent-primary);
}
.bc-top {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  color: var(--text-secondary);
}
.bc-source {
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.pin-ico {
  color: var(--accent-primary);
  flex-shrink: 0;
}
.bc-time {
  margin-left: auto;
  flex-shrink: 0;
  font-size: 10px;
}
.bc-title {
  font-size: var(--text-sm);
  font-weight: 600;
  line-height: 1.3;
}
.bc-summary {
  font-size: var(--text-xs);
  color: var(--text-secondary);
  line-height: 1.4;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.briefing-detail {
  border-radius: var(--radius-md);
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  padding: 18px 22px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.detail-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--border-subtle);
}
.detail-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  margin-bottom: 6px;
}
.detail-time {
  font-size: 11px;
  color: var(--text-secondary);
}
.detail-title {
  margin: 0;
  font-size: var(--text-lg);
  font-weight: 600;
}
.detail-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.detail-summary-callout {
  padding: 10px 14px;
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  font-size: var(--text-sm);
  color: var(--text-primary);
  line-height: 1.45;
}
.briefing-html {
  font-size: var(--text-sm);
  line-height: 1.6;
  color: var(--text-primary);
}
.briefing-html :deep(.briefing-section) {
  margin-bottom: 14px;
}
.briefing-html :deep(h2),
.briefing-html :deep(h3),
.briefing-html :deep(h4) {
  margin: 14px 0 6px;
  font-weight: 600;
  color: var(--text-primary);
}
.briefing-html :deep(h3) {
  font-size: 14px;
}
.briefing-html :deep(ul),
.briefing-html :deep(ol) {
  margin: 6px 0 10px;
  padding-left: 20px;
}
.briefing-html :deep(li) {
  margin-bottom: 4px;
}
.briefing-html :deep(table) {
  width: 100%;
  border-collapse: collapse;
  margin: 10px 0;
  font-size: var(--text-xs);
}
.briefing-html :deep(th),
.briefing-html :deep(td) {
  padding: 7px 10px;
  border: 1px solid var(--border-subtle);
  text-align: left;
}
.briefing-html :deep(th) {
  background: var(--bg-elevated);
  font-weight: 600;
}
.briefing-html :deep(.briefing-callout) {
  padding: 10px 12px;
  border-left: 3px solid var(--accent-primary);
  background: var(--bg-elevated);
  border-radius: var(--radius-sm);
  margin: 10px 0;
}
.briefing-html :deep(.badge) {
  display: inline-block;
  padding: 1px 6px;
  border-radius: var(--radius-sm);
  font-size: 11px;
  font-weight: 600;
}
.briefing-html :deep(.badge-urgent) {
  background: color-mix(in srgb, var(--status-danger) 18%, transparent);
  color: var(--status-danger);
}
.briefing-html :deep(.badge-warning) {
  background: color-mix(in srgb, var(--status-approval) 18%, transparent);
  color: var(--status-approval);
}
.briefing-html :deep(.badge-info) {
  background: var(--accent-soft);
  color: var(--accent-primary);
}
.briefing-html :deep(code) {
  font-family: var(--font-mono);
  font-size: 0.9em;
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--bg-elevated);
}
.briefing-fallback {
  margin: 0;
  white-space: pre-wrap;
  font-family: inherit;
  font-size: var(--text-sm);
}
@media (max-width: 860px) {
  .attention-split {
    grid-template-columns: 1fr;
  }
}
</style>
