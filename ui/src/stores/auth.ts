import { defineStore } from 'pinia';
import { ref, computed } from 'vue';

export type UserRole = 'owner' | 'adult' | 'child';

export interface UserInfo {
  id: string;
  username: string;
  display_name: string;
  role: UserRole;
  is_active: boolean;
}

export interface SessionInfo {
  id: string;
  user_id?: string;
  user?: UserInfo | null;
  device_name: string;
  platform: string;
  last_seen_at: string;
  expires_at: string;
  created_at: string;
}

const STORAGE_KEY = 'alberto_auth_v1';

export const useAuthStore = defineStore('auth', () => {
  const accessToken = ref<string | null>(null);
  const refreshToken = ref<string | null>(null);
  const session = ref<SessionInfo | null>(null);

  // Hydrate from localStorage
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as {
        accessToken?: string;
        refreshToken?: string;
        session?: SessionInfo;
      };
      accessToken.value = parsed.accessToken ?? null;
      refreshToken.value = parsed.refreshToken ?? null;
      session.value = parsed.session ?? null;
    }
  } catch {
    // Ignore corrupt localStorage
  }

  const isAuthenticated = computed(() => Boolean(accessToken.value));
  const currentUser = computed<UserInfo | null>(() => session.value?.user ?? null);
  const isOwner = computed(() => (currentUser.value?.role ?? 'owner') === 'owner');
  const isChild = computed(() => currentUser.value?.role === 'child');

  function setTokens(tokens: {
    access_token: string;
    refresh_token: string;
    session: SessionInfo;
  }) {
    accessToken.value = tokens.access_token;
    refreshToken.value = tokens.refresh_token;
    session.value = tokens.session;
    localStorage.setItem(
      STORAGE_KEY,
      JSON.stringify({
        accessToken: tokens.access_token,
        refreshToken: tokens.refresh_token,
        session: tokens.session,
      }),
    );
  }

  function clear() {
    accessToken.value = null;
    refreshToken.value = null;
    session.value = null;
    localStorage.removeItem(STORAGE_KEY);
  }

  return {
    accessToken,
    refreshToken,
    session,
    isAuthenticated,
    currentUser,
    isOwner,
    isChild,
    setTokens,
    clear,
  };
});
