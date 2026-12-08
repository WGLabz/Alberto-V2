import { useAuthStore } from '@/stores/auth';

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

// Single-flight refresh mutex so concurrent 401s never race refresh-token rotation
let refreshInFlight: Promise<boolean> | null = null;

export function useApi() {
  const auth = useAuthStore();

  async function tryRefresh(): Promise<boolean> {
    if (!auth.refreshToken) return false;
    if (refreshInFlight) return refreshInFlight;

    refreshInFlight = (async () => {
      try {
        const res = await fetch('/api/v1/auth/refresh', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ refresh_token: auth.refreshToken }),
        });
        if (!res.ok) {
          auth.clear();
          return false;
        }
        const data = await res.json();
        auth.setTokens(data);
        return true;
      } catch {
        return false;
      } finally {
        refreshInFlight = null;
      }
    })();

    return refreshInFlight;
  }

  async function authorizedFetch(
    path: string,
    options: RequestInit & { idempotent?: boolean; skipAuth?: boolean } = {},
  ): Promise<Response> {
    const headers = new Headers(options.headers ?? {});
    if (!options.skipAuth && auth.accessToken) {
      headers.set('Authorization', `Bearer ${auth.accessToken}`);
    }
    if (options.idempotent && !headers.has('Idempotency-Key')) {
      headers.set('Idempotency-Key', makeIdempotencyKey());
    }
    if (options.body && !(options.body instanceof FormData) && !headers.has('Content-Type')) {
      headers.set('Content-Type', 'application/json');
    }

    let res = await fetch(path, { ...options, headers });
    if (res.status === 401 && !options.skipAuth && (await tryRefresh())) {
      headers.set('Authorization', `Bearer ${auth.accessToken}`);
      res = await fetch(path, { ...options, headers });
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

  return { request, authorizedFetch };
}
