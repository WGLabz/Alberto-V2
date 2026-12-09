/**
 * Token hand-off for the mobile app's embedded WebView (`/embed/*` routes).
 *
 * The Flutter app opens `/embed/village#access=<jwt>&refresh=<jwt>`. The fragment is never
 * sent to the server (so it stays out of access logs). We move it into the same
 * localStorage entry the auth store hydrates from, then scrub it from the URL.
 */
const STORAGE_KEY = 'alberto_auth_v1';

export function adoptEmbedTokens(): void {
  if (!window.location.pathname.startsWith('/embed/')) return;
  const params = new URLSearchParams(window.location.hash.replace(/^#/, ''));
  const accessToken = params.get('access');
  if (!accessToken) return;
  localStorage.setItem(
    STORAGE_KEY,
    JSON.stringify({ accessToken, refreshToken: params.get('refresh') ?? undefined }),
  );
  history.replaceState(null, '', window.location.pathname + window.location.search);
}
