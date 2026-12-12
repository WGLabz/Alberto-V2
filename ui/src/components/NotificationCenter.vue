<script setup lang="ts">
import { computed, ref } from 'vue';
import { useRouter } from 'vue-router';
import { AlertTriangle, Bell, CheckCheck, Info, ShieldAlert, Trash2 } from 'lucide-vue-next';
import BaseBadge from './base/BaseBadge.vue';
import BaseButton from './base/BaseButton.vue';
import BaseDrawer from './base/BaseDrawer.vue';
import { useNotificationsStore, type AppNotification } from '@/stores/notifications';

const props = defineProps<{
  pendingApprovalCount?: number;
}>();

const router = useRouter();
const store = useNotificationsStore();
const open = ref(false);
const filter = ref<'all' | 'action' | 'update'>('all');

const totalAttention = computed(() => store.unreadCount + (props.pendingApprovalCount ?? 0));
const hasUrgent = computed(() => (props.pendingApprovalCount ?? 0) > 0 || store.actionCount > 0);

const filteredItems = computed(() => {
  if (filter.value === 'all') return store.items;
  if (filter.value === 'action') return store.items.filter((i) => i.kind === 'action' || i.kind === 'alert');
  return store.items.filter((i) => i.kind === 'update');
});

function formatRelative(iso: string): string {
  const diff = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 1000));
  if (diff < 60) return 'Just now';
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
  return new Date(iso).toLocaleDateString();
}

function handleItemClick(item: AppNotification) {
  store.markRead(item.id);
  open.value = false;
  if (item.route) {
    void router.push(item.route);
  }
}

function goApprovals() {
  open.value = false;
  void router.push('/approvals');
}
</script>

<template>
  <BaseButton
    variant="ghost"
    size="sm"
    class="notif-trigger"
    aria-label="Notifications"
    data-testid="notification-bell"
    @click="open = true"
  >
    <Bell :size="16" />
    <span
      v-if="totalAttention > 0"
      class="notif-count"
      :class="{ urgent: hasUrgent }"
      data-testid="notification-count"
    >
      {{ totalAttention > 99 ? '99+' : totalAttention }}
    </span>
  </BaseButton>

  <BaseDrawer :open="open" title="Notifications" @close="open = false">
    <div class="notif-panel stack">
      <div class="row-between">
        <div class="segmented">
          <button
            type="button"
            class="segmented-btn"
            :class="{ active: filter === 'all' }"
            @click="filter = 'all'"
          >
            All
          </button>
          <button
            type="button"
            class="segmented-btn"
            :class="{ active: filter === 'action' }"
            @click="filter = 'action'"
          >
            Action Needed
          </button>
          <button
            type="button"
            class="segmented-btn"
            :class="{ active: filter === 'update' }"
            @click="filter = 'update'"
          >
            Updates
          </button>
        </div>

        <div class="row">
          <BaseButton
            v-if="store.unreadCount > 0"
            variant="ghost"
            size="sm"
            title="Mark all read"
            @click="store.markAllRead()"
          >
            <CheckCheck :size="14" />
          </BaseButton>
          <BaseButton
            v-if="store.items.some((i) => i.read)"
            variant="ghost"
            size="sm"
            title="Clear read"
            @click="store.clearRead()"
          >
            <Trash2 :size="14" />
          </BaseButton>
        </div>
      </div>

      <!-- Pinned HITL attention banner when approvals are pending -->
      <div
        v-if="(pendingApprovalCount ?? 0) > 0 && filter !== 'update'"
        class="hitl-banner"
        role="button"
        tabindex="0"
        @click="goApprovals"
        @keydown.enter="goApprovals"
      >
        <div class="row">
          <ShieldAlert :size="18" class="hitl-icon" />
          <div class="stack" style="gap: 2px">
            <strong>{{ pendingApprovalCount }} HITL {{ pendingApprovalCount === 1 ? 'Approval' : 'Approvals' }} Pending</strong>
            <span class="muted">High-risk tool execution requires your review.</span>
          </div>
        </div>
        <BaseBadge tone="approval">Review</BaseBadge>
      </div>

      <div v-if="filteredItems.length === 0 && (pendingApprovalCount ?? 0) === 0" class="empty-state">
        <Bell :size="24" />
        <p class="empty-state-title">All caught up</p>
        <p class="muted">No new alerts or pending actions right now.</p>
      </div>

      <div v-else class="notif-list stack">
        <button
          v-for="item in filteredItems"
          :key="item.id"
          type="button"
          class="notif-item"
          :class="{ unread: !item.read }"
          @click="handleItemClick(item)"
        >
          <div class="notif-item-icon">
            <ShieldAlert v-if="item.kind === 'action'" :size="16" class="tone-approval-ic" />
            <AlertTriangle v-else-if="item.kind === 'alert'" :size="16" class="tone-danger-ic" />
            <Info v-else :size="16" class="tone-info-ic" />
          </div>
          <div class="notif-item-body">
            <div class="row-between">
              <strong class="notif-item-title">{{ item.title }}</strong>
              <span class="notif-time">{{ formatRelative(item.createdAt) }}</span>
            </div>
            <p class="notif-item-text">{{ item.body }}</p>
          </div>
          <span v-if="!item.read" class="unread-dot" aria-label="Unread" />
        </button>
      </div>
    </div>
  </BaseDrawer>
</template>

<style scoped>
.notif-trigger {
  position: relative;
}
.notif-count {
  position: absolute;
  top: 1px;
  right: 1px;
  min-width: 16px;
  height: 16px;
  padding: 0 4px;
  border-radius: var(--radius-sm);
  background: var(--accent-primary);
  color: var(--text-on-accent);
  font-size: 10px;
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  line-height: 1;
}
.notif-count.urgent {
  background: var(--status-approval);
  color: var(--text-on-approval);
}
.hitl-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  border: 1px solid color-mix(in srgb, var(--status-approval) 45%, transparent);
  background: color-mix(in srgb, var(--status-approval) 11%, transparent);
  cursor: pointer;
  transition: border-color var(--transition-fast), background var(--transition-fast);
}
.hitl-banner:hover {
  border-color: var(--status-approval);
  background: color-mix(in srgb, var(--status-approval) 16%, transparent);
}
.hitl-icon {
  color: var(--status-approval);
  flex-shrink: 0;
}
.notif-list {
  gap: var(--space-2);
}
.notif-item {
  width: 100%;
  text-align: left;
  display: flex;
  align-items: flex-start;
  gap: var(--space-3);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  cursor: pointer;
  position: relative;
  transition: border-color var(--transition-fast), background var(--transition-fast);
}
.notif-item:hover {
  border-color: var(--border-strong);
  background: var(--bg-elevated);
}
.notif-item.unread {
  background: var(--bg-elevated);
  border-color: var(--border-strong);
}
.notif-item-icon {
  margin-top: 2px;
  flex-shrink: 0;
}
.tone-approval-ic { color: var(--status-approval); }
.tone-danger-ic { color: var(--status-danger); }
.tone-info-ic { color: var(--accent-primary); }
.notif-item-body {
  flex: 1;
  min-width: 0;
}
.notif-item-title {
  font-size: var(--text-sm);
  color: var(--text-primary);
}
.notif-time {
  font-size: var(--text-xs);
  color: var(--text-secondary);
  white-space: nowrap;
}
.notif-item-text {
  font-size: var(--text-xs);
  color: var(--text-secondary);
  margin-top: 2px;
  line-height: 1.4;
}
.unread-dot {
  width: 7px;
  height: 7px;
  border-radius: var(--radius-full);
  background: var(--accent-primary);
  margin-top: 6px;
  flex-shrink: 0;
}
</style>
