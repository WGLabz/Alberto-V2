import { isTokenExpiringSoon, useAuthStore } from '@/stores/auth';

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
    public readonly retryable = false,
  ) {
    super(message);
  }
}

const ERROR_UX_MAP: Record<string, string> = {
  INFERENCE_UNREACHABLE:
    'Mac mini oMLX server is unreachable. Check LAN/power or switch this bot’s LLM endpoint.',
  AGENT_OFFLINE: 'Specialist is offline. Start the bot to continue.',
  AGENT_UNAVAILABLE: 'Agent is currently unavailable.',
  APPROVAL_EXPIRED: 'Approval expired or changed — ask Butler to retry if still needed.',
  APPROVAL_HASH_MISMATCH: 'Approval arguments changed — rejected for safety.',
  CONFLICT_HASH_MISMATCH: 'Markdown file changed on disk while you were editing.',
};

export function mapApiErrorMessage(code: string, fallback: string): string {
  return ERROR_UX_MAP[code] ?? fallback;
}

export function makeIdempotencyKey(): string {
  return `idem_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 10)}`;
}

export const PROACTIVE_REFRESH_SKEW_MS = 90_000;
const CROSS_TAB_REFRESH_LOCK = 'alberto_auth_refresh';

// Single-flight refresh mutex so concurrent 401s in the same tab never race refresh-token rotation
let refreshInFlight: Promise<boolean> | null = null;

async function withCrossTabLock<T>(lockName: string, fn: () => Promise<T>): Promise<T> {
  const locks = typeof navigator !== 'undefined' ? navigator.locks : undefined;
  if (locks && typeof locks.request === 'function') {
    return locks.request(lockName, fn);
  }
  return fn();
}

export function useApi() {
  const auth = useAuthStore();

  async function tryRefresh(failedAccessToken?: string): Promise<boolean> {
    if (refreshInFlight) return refreshInFlight;

    const promise = withCrossTabLock(CROSS_TAB_REFRESH_LOCK, async () => {
      try {
        // Re-read localStorage in case another tab already rotated tokens while we waited
        auth.syncFromStorage();

        if (
          auth.accessToken &&
          ((failedAccessToken && auth.accessToken !== failedAccessToken) ||
            (!failedAccessToken && !isTokenExpiringSoon(auth.accessToken, PROACTIVE_REFRESH_SKEW_MS)))
        ) {
          return true;
        }

        const refreshToUse = auth.refreshToken;
        if (!refreshToUse) return false;

        const res = await fetch('/api/v1/auth/refresh', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ refresh_token: refreshToUse }),
        });
        if (!res.ok) {
          // Only clear session on definitive auth rejection (401/403), never on transient 5xx/429
          if (res.status === 401 || res.status === 403) {
            // Re-check storage in case another tab rotated without Web Locks support
            auth.syncFromStorage();
            if (auth.refreshToken && auth.refreshToken !== refreshToUse && auth.accessToken) {
              return true;
            }
            auth.clear();
          }
          return false;
        }
        const data = await res.json();
        auth.setTokens(data);
        return true;
      } catch {
        // Transient network error — keep existing tokens so user is not logged out
        return false;
      }
    });

    refreshInFlight = promise;
    try {
      return await promise;
    } finally {
      if (refreshInFlight === promise) {
        refreshInFlight = null;
      }
    }
  }

  async function authorizedFetch(
    path: string,
    options: RequestInit & { idempotent?: boolean; skipAuth?: boolean } = {},
  ): Promise<Response> {
    if (!options.skipAuth) {
      if (
        auth.accessToken &&
        auth.refreshToken &&
        isTokenExpiringSoon(auth.accessToken, PROACTIVE_REFRESH_SKEW_MS)
      ) {
        await tryRefresh();
      }
    }

    const headers = new Headers(options.headers ?? {});
    const usedToken = !options.skipAuth ? auth.accessToken : null;
    if (usedToken) {
      headers.set('Authorization', `Bearer ${usedToken}`);
    }
    if (options.idempotent && !headers.has('Idempotency-Key')) {
      headers.set('Idempotency-Key', makeIdempotencyKey());
    }
    if (options.body && !(options.body instanceof FormData) && !headers.has('Content-Type')) {
      headers.set('Content-Type', 'application/json');
    }

    let res = await fetch(path, { ...options, headers });
    if (res.status === 401 && !options.skipAuth && (await tryRefresh(usedToken ?? undefined))) {
      if (auth.accessToken) {
        headers.set('Authorization', `Bearer ${auth.accessToken}`);
        res = await fetch(path, { ...options, headers });
      }
    }
    return res;
  }

  async function request<T>(
    path: string,
    options: RequestInit & { idempotent?: boolean; skipAuth?: boolean } = {},
  ): Promise<T> {
    const res = await authorizedFetch(path, options);

    if (!res.ok) {
      let code = 'API_ERROR';
      let msg = `Request failed (${res.status})`;
      let retryable = false;
      try {
        const body = await res.json();
        const err = body?.detail?.error ?? body?.error;
        if (err) {
          code = String(err.code ?? code);
          msg = mapApiErrorMessage(code, String(err.message ?? msg));
          retryable = Boolean(err.retryable);
        } else if (typeof body?.detail === 'string') {
          msg = body.detail;
        }
      } catch {
        // Non-JSON error body
      }
      throw new ApiError(res.status, code, msg, retryable);
    }

    return (await res.json()) as T;
  }

  return { request, authorizedFetch, tryRefresh };
}
