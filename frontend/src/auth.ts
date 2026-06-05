/**
 * Lightweight client-side auth state: JWT storage, login/logout, and a fetch
 * interceptor that attaches the Bearer token to all same-origin /api requests
 * and redirects to login on 401.
 */

const TOKEN_KEY = 'klarlens_token';

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY);
}

export function isAuthenticated(): boolean {
  return !!getToken();
}

/** Notify the app shell that auth state changed (login/logout). */
function emitAuthChange(): void {
  window.dispatchEvent(new CustomEvent('auth-changed'));
}

export async function login(email: string, password: string): Promise<void> {
  const resp = await fetch('/api/v1/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password }),
  });
  if (!resp.ok) {
    const detail =
      resp.status === 401 ? 'Incorrect email or password' : `Login failed (${resp.status})`;
    throw new Error(detail);
  }
  const data = await resp.json();
  setToken(data.access_token);
  emitAuthChange();
}

export function logout(): void {
  clearToken();
  emitAuthChange();
}

/** Append the auth token to a WebSocket URL as a query param. */
export function authorizeWsUrl(url: string): string {
  const token = getToken();
  if (!token) return url;
  const sep = url.includes('?') ? '&' : '?';
  return `${url}${sep}token=${encodeURIComponent(token)}`;
}

let installed = false;

/**
 * Wrap window.fetch once so every /api request carries the Bearer token and a
 * 401 triggers logout. This keeps existing components' raw fetch() calls working
 * without touching each call site.
 */
export function installAuthFetch(): void {
  if (installed) return;
  installed = true;
  const original = window.fetch.bind(window);

  window.fetch = async (input: RequestInfo | URL, init: RequestInit = {}): Promise<Response> => {
    const url =
      typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
    const isApi = url.startsWith('/api/') || url.includes('/api/v1/');
    const isAuthRoute = url.includes('/api/v1/auth/');

    if (isApi && !isAuthRoute) {
      const token = getToken();
      if (token) {
        const headers = new Headers(
          init.headers ||
            (typeof input !== 'string' && !(input instanceof URL) ? input.headers : undefined),
        );
        if (!headers.has('Authorization')) {
          headers.set('Authorization', `Bearer ${token}`);
        }
        init = { ...init, headers };
      }
    }

    const resp = await original(input as RequestInfo, init);

    if (resp.status === 401 && isApi && !isAuthRoute) {
      logout();
    }
    return resp;
  };
}
