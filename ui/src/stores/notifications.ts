import { computed, ref } from 'vue';
import { defineStore } from 'pinia';

export type NotificationKind = 'action' | 'update' | 'alert';

export interface AppNotification {
  id: string;
  kind: NotificationKind;
  title: string;
  body: string;
  createdAt: string;
  read: boolean;
  route?: string;
  agentId?: string;
}

export const useNotificationsStore = defineStore('notifications', () => {
  const items = ref<AppNotification[]>([]);

  const unreadCount = computed(() => items.value.filter((n) => !n.read).length);
  const actionCount = computed(() => items.value.filter((n) => !n.read && n.kind === 'action').length);

  function push(entry: Omit<AppNotification, 'read' | 'createdAt'> & { createdAt?: string }) {
    if (items.value.some((n) => n.id === entry.id)) return;
    items.value.unshift({
      ...entry,
      createdAt: entry.createdAt ?? new Date().toISOString(),
      read: false,
    });
    if (items.value.length > 80) {
      items.value.length = 80;
    }
  }

  function remove(id: string) {
    items.value = items.value.filter((n) => n.id !== id);
  }

  function markRead(id: string) {
    const target = items.value.find((n) => n.id === id);
    if (target) target.read = true;
  }

  function markAllRead() {
    for (const item of items.value) {
      item.read = true;
    }
  }

  function markApprovalsRead() {
    for (const item of items.value) {
      if (item.kind === 'action' || item.route === '/approvals') {
        item.read = true;
      }
    }
  }

  function clearRead() {
    items.value = items.value.filter((n) => !n.read);
  }

  return {
    items,
    unreadCount,
    actionCount,
    push,
    remove,
    markRead,
    markAllRead,
    markApprovalsRead,
    clearRead,
  };
});
