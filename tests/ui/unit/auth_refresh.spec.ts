import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { createPinia, setActivePinia } from 'pinia';
import {
  decodeJwtExpMs,
  isTokenExpiringSoon,
  useAuthStore,
  type SessionInfo,
} from '../../../ui/src/stores/auth';
import { useApi } from '../../../ui/src/composables/useApi';

function makeJwt(expEpochSec: number): string {
  const header = btoa(JSON.stringify({ alg: 'HS256', typ: 'JWT' }))
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/, '');
  const payload = btoa(JSON.stringify({ sub: 'usr_primary', sid: 'sess_1', exp: expEpochSec }))
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/, '');
  return `${header}.${payload}.sig`;
}

const SAMPLE_SESSION: SessionInfo = {
  id: 'sess_1',
  user_id: 'usr_primary',
  device_name: 'Test Browser',
  platform: 'web',
  last_seen_at: '2026-01-01T00:00:00Z',
  expires_at: '2026-04-01T00:00:00Z',
  created_at: '2026-01-01T00:00:00Z',
};

describe('Auth token expiry, cross-tab sync, and refresh resilience', () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    localStorage.clear();
    setActivePinia(createPinia());
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  it('decodes JWT exp and detects near-expiry tokens', () => {
    const nowSec = Math.floor(Date.now() / 1000);
    const fresh = makeJwt(nowSec + 600);
    const expiringSoon = makeJwt(nowSec + 30);
    const expired = makeJwt(nowSec - 10);

    expect(decodeJwtExpMs(fresh)).toBe((nowSec + 600) * 1000);
    expect(decodeJwtExpMs('not-a-jwt')).toBeNull();
    expect(isTokenExpiringSoon(fresh, 90_000)).toBe(false);
    expect(isTokenExpiringSoon(expiringSoon, 90_000)).toBe(true);
    expect(isTokenExpiringSoon(expired, 90_000)).toBe(true);
  });

  it('proactively refreshes an expiring token before calling the API endpoint', async () => {
    const nowSec = Math.floor(Date.now() / 1000);
    const expiringAccess = makeJwt(nowSec + 20);
    const freshAccess = makeJwt(nowSec + 900);

    const auth = useAuthStore();
    auth.setTokens({
      access_token: expiringAccess,
      refresh_token: 'rt_1',
      session: SAMPLE_SESSION,
    });

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === '/api/v1/auth/refresh') {
        return new Response(
          JSON.stringify({
            access_token: freshAccess,
            refresh_token: 'rt_2',
            session: SAMPLE_SESSION,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      const headers = new Headers(init?.headers);
      expect(headers.get('Authorization')).toBe(`Bearer ${freshAccess}`);
      return new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });
    globalThis.fetch = fetchMock as typeof fetch;

    const { request } = useApi();
    const res = await request<{ ok: boolean }>('/api/v1/agents');
    expect(res.ok).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(auth.accessToken).toBe(freshAccess);
    expect(auth.refreshToken).toBe('rt_2');
  });

  it('adopts tokens rotated by another tab in localStorage without re-calling /auth/refresh', async () => {
    const nowSec = Math.floor(Date.now() / 1000);
    const oldAccess = makeJwt(nowSec + 300);
    const tab2Access = makeJwt(nowSec + 900);

    const auth = useAuthStore();
    auth.setTokens({
      access_token: oldAccess,
      refresh_token: 'rt_1',
      session: SAMPLE_SESSION,
    });

    // Simulate another tab rotating tokens in localStorage while this tab still holds oldAccess in memory
    localStorage.setItem(
      'alberto_auth_v1',
      JSON.stringify({
        accessToken: tab2Access,
        refreshToken: 'rt_2',
        session: SAMPLE_SESSION,
      }),
    );

    let apiCalls = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === '/api/v1/auth/refresh') {
        throw new Error('Should not call /api/v1/auth/refresh when another tab already rotated');
      }
      apiCalls += 1;
      const headers = new Headers(init?.headers);
      if (headers.get('Authorization') === `Bearer ${oldAccess}`) {
        return new Response(JSON.stringify({ detail: 'expired' }), { status: 401 });
      }
      expect(headers.get('Authorization')).toBe(`Bearer ${tab2Access}`);
      return new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });
    globalThis.fetch = fetchMock as typeof fetch;

    const { request } = useApi();
    const res = await request<{ ok: boolean }>('/api/v1/agents');
    expect(res.ok).toBe(true);
    expect(apiCalls).toBe(2);
    expect(auth.accessToken).toBe(tab2Access);
    expect(auth.refreshToken).toBe('rt_2');
  });

  it('preserves tokens on transient 503 during refresh instead of logging the user out', async () => {
    const nowSec = Math.floor(Date.now() / 1000);
    const expiredAccess = makeJwt(nowSec - 10);

    const auth = useAuthStore();
    auth.setTokens({
      access_token: expiredAccess,
      refresh_token: 'rt_1',
      session: SAMPLE_SESSION,
    });

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      if (String(input) === '/api/v1/auth/refresh') {
        return new Response('Bad Gateway', { status: 503 });
      }
      return new Response(JSON.stringify({ detail: 'expired' }), { status: 401 });
    });
    globalThis.fetch = fetchMock as typeof fetch;

    const { tryRefresh } = useApi();
    const ok = await tryRefresh();
    expect(ok).toBe(false);
    expect(auth.isAuthenticated).toBe(true);
    expect(auth.refreshToken).toBe('rt_1');
  });

  it('clears tokens on definitive 401 from /auth/refresh when no newer token exists', async () => {
    const nowSec = Math.floor(Date.now() / 1000);
    const expiredAccess = makeJwt(nowSec - 10);

    const auth = useAuthStore();
    auth.setTokens({
      access_token: expiredAccess,
      refresh_token: 'rt_revoked',
      session: SAMPLE_SESSION,
    });

    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ detail: 'revoked' }), { status: 401 }));
    globalThis.fetch = fetchMock as typeof fetch;

    const { tryRefresh } = useApi();
    const ok = await tryRefresh();
    expect(ok).toBe(false);
    expect(auth.isAuthenticated).toBe(false);
    expect(auth.refreshToken).toBeNull();
  });
});
