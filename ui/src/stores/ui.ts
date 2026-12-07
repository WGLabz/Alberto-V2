import { defineStore } from 'pinia';
import { ref } from 'vue';

const THEME_KEY = 'alberto_theme';
const SIDEBAR_KEY = 'alberto_sidebar_expanded';

export const useUiStore = defineStore('ui', () => {
  const savedTheme = localStorage.getItem(THEME_KEY);
  const theme = ref<'dark' | 'light'>(savedTheme === 'light' ? 'light' : 'dark');
  const sidebarExpanded = ref<boolean>(localStorage.getItem(SIDEBAR_KEY) === 'true');
  const toastMessage = ref<string | null>(null);
  const toastTone = ref<'info' | 'danger' | 'success'>('info');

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

  let toastTimer: ReturnType<typeof setTimeout> | null = null;
  function showToast(msg: string, tone: 'info' | 'danger' | 'success' = 'info') {
    toastMessage.value = msg;
    toastTone.value = tone;
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      toastMessage.value = null;
    }, 3500);
  }

  // Initialize DOM attribute immediately
  document.documentElement.setAttribute('data-theme', theme.value);

  return {
    theme,
    sidebarExpanded,
    toastMessage,
    toastTone,
    applyTheme,
    toggleTheme,
    toggleSidebar,
    showToast,
  };
});
