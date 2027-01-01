import { defineStore } from 'pinia';
import { computed, ref } from 'vue';

const THEME_KEY = 'alberto_theme';
const SIDEBAR_KEY = 'alberto_sidebar_expanded';

export interface ToastItem {
  id: number;
  message: string;
  tone: 'info' | 'danger' | 'success';
}

export const useUiStore = defineStore('ui', () => {
  const embedTheme =
    window.location.pathname.startsWith('/embed/')
      ? new URLSearchParams(window.location.search).get('theme')
      : null;
  const savedTheme = localStorage.getItem(THEME_KEY);
  const initialTheme: 'dark' | 'light' =
    embedTheme === 'light' || embedTheme === 'dark'
      ? embedTheme
      : savedTheme === 'light'
        ? 'light'
        : 'dark';
  const theme = ref<'dark' | 'light'>(initialTheme);
  const sidebarExpanded = ref<boolean>(localStorage.getItem(SIDEBAR_KEY) === 'true');
  const unreadAttentionCount = ref<number>(0);
  const toasts = ref<ToastItem[]>([]);
  let nextToastId = 1;

  // Backward-compatible computed getters for legacy consumers/tests
  const toastMessage = computed<string | null>(
    () => toasts.value[toasts.value.length - 1]?.message ?? null,
  );
  const toastTone = computed<'info' | 'danger' | 'success'>(
    () => toasts.value[toasts.value.length - 1]?.tone ?? 'info',
  );

  function applyTheme(next: 'dark' | 'light') {
    theme.value = next;
    document.documentElement.setAttribute('data-theme', next);
    localStorage.setItem(THEME_KEY, next);
  }

  function toggleTheme() {
    applyTheme(theme.value === 'dark' ? 'light' : 'dark');
  }

  function toggleSidebar() {
    sidebarExpanded.value = !sidebarExpanded.value;
    localStorage.setItem(SIDEBAR_KEY, String(sidebarExpanded.value));
  }

  function dismissToast(id: number) {
    toasts.value = toasts.value.filter((t) => t.id !== id);
  }

  function showToast(msg: string, tone: 'info' | 'danger' | 'success' = 'info') {
    const id = nextToastId++;
    toasts.value = [...toasts.value.slice(-2), { id, message: msg, tone }];
    setTimeout(() => {
      dismissToast(id);
    }, 4000);
  }

  function setUnreadAttentionCount(n: number) {
    unreadAttentionCount.value = Math.max(0, Math.floor(n));
  }

  // Initialize DOM attribute immediately & expose live theme hook for mobile WebViews
  document.documentElement.setAttribute('data-theme', theme.value);
  (window as unknown as { __albertoSetTheme?: (next: string) => void }).__albertoSetTheme = (
    next: string,
  ) => {
    if (next === 'light' || next === 'dark') {
      applyTheme(next);
    }
  };

  return {
    theme,
    sidebarExpanded,
    unreadAttentionCount,
    toasts,
    toastMessage,
    toastTone,
    applyTheme,
    toggleTheme,
    toggleSidebar,
    setUnreadAttentionCount,
    showToast,
    dismissToast,
  };
});
