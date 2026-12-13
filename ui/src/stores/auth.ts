import { defineStore } from 'pinia';
import { ref, computed } from 'vue';

export type UserRole = 'owner' | 'adult' | 'child';

export interface UserRelationshipInfo {
  id: string;
  user_id: string;
  related_user_id: string;
  related_display_name: string;
  relation_type: string;
  created_at?: string;
}

export interface UserInfo {
  id: string;
  username: string;
  display_name: string;
  role: UserRole;
  is_active: boolean;
  email?: string;
  dob?: string;
  relationship_label?: string;
  school_or_work?: string;
  notes?: string;
  avatar_color?: string;
  avatar_style?: 'neutral' | 'male' | 'female';
  telegram_user_id?: string;
  relationships?: UserRelationshipInfo[];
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

interface StoredAuthPayload {
  accessToken?: string;
  refreshToken?: string;
  session?: SessionInfo | null;
}

/** Decode a JWT's `exp` claim in epoch milliseconds, or null if unavailable/malformed. */
export function decodeJwtExpMs(token: string | null | undefined): number | null {
  if (!token) return null;
  const parts = token.split('.');
  if (parts.length < 2) return null;
  try {
    const base64 = parts[1].replace(/-/g, '+').replace(/_/g, '/');
    const padded = base64.padEnd(base64.length + ((4 - (base64.length % 4)) % 4), '=');
    const json = atob(padded);
    const payload = JSON.parse(json) as { exp?: unknown };
    return typeof payload.exp === 'number' && Number.isFinite(payload.exp)
      ? payload.exp * 1000
      : null;
  } catch {
    return null;
  }
}

/** True when a JWT has an `exp` claim that is already expired or within `skewMs` of expiring. */
export function isTokenExpiringSoon(
  token: string | null | undefined,
  skewMs = 60_000,
): boolean {
  const expMs = decodeJwtExpMs(token);
  if (expMs === null) return false;
  return Date.now() >= expMs - skewMs;
}

function readStoredAuth(): StoredAuthPayload | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    return JSON.parse(raw) as StoredAuthPayload;
  } catch {
    return null;
  }
}

let storageListenerAttached = false;

export const useAuthStore = defineStore('auth', () => {
  const accessToken = ref<string | null>(null);
  const refreshToken = ref<string | null>(null);
  const session = ref<SessionInfo | null>(null);

  function syncFromStorage() {
    const parsed = readStoredAuth();
    accessToken.value = parsed?.accessToken ?? null;
    refreshToken.value = parsed?.refreshToken ?? null;
    session.value = parsed?.session ?? null;
  }

  // Hydrate from localStorage
  syncFromStorage();

  // Keep tokens synchronized across open browser tabs so refresh-token rotation
  // in one tab never leaves another tab with a stale/revoked refresh token.
  if (typeof window !== 'undefined' && !storageListenerAttached) {
    storageListenerAttached = true;
    window.addEventListener('storage', (ev: StorageEvent) => {
      if (ev.key === null || ev.key === STORAGE_KEY) {
        try {
          useAuthStore().syncFromStorage();
        } catch {
          // Store may not be active during teardown
        }
      }
    });
  }

  const isAuthenticated = computed(() => Boolean(accessToken.value));
  const currentUser = computed<UserInfo | null>(() => session.value?.user ?? null);
  const isOwner = computed(() => currentUser.value?.role === 'owner');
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

  function updateCurrentUser(user: UserInfo) {
    if (!session.value) return;
    session.value = { ...session.value, user };
    localStorage.setItem(
      STORAGE_KEY,
      JSON.stringify({
        accessToken: accessToken.value,
        refreshToken: refreshToken.value,
        session: session.value,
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
    syncFromStorage,
    updateCurrentUser,
    clear,
  };
});
