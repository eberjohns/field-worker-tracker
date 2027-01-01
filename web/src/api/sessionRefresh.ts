// Keeping the web session alive (audit FE-4). The access token lasts 60 minutes; the httpOnly
// refresh cookie (30 days, DEC-83) gets a new one from POST /auth/refresh. Before this, nothing
// called it: every office user was signed out about once an hour, mid-form.
//
// - One refresh at a time, in this tab and across tabs (Web Locks): the server rotates the
//   refresh token, so a second refresh with the old cookie would be refused.
// - A call answered 401 is refreshed and retried once (the fetch interceptor in AuthContext);
//   the AuthProvider also refreshes shortly before the token expires.
// - Only when the refresh fails does the user go to the sign-in page, with a return URL.

export const TOKEN_KEY = "fwt_token";
export const USER_KEY = "fwt_user";
export const TOKEN_REFRESHED_EVENT = "fwt:token-refreshed";
export const REFRESH_URL = "/api/v1/auth/refresh";
// Refresh this long before the token expires.
export const REFRESH_AHEAD_MS = 2 * 60 * 1000;
// A refused refresh is tried once more after this long (well inside the server's 60 s reuse
// grace, so the retry never ends the sign-in): see `refreshAccessToken`.
export const REFRESH_RETRY_MS = 1500;

const LOCK_NAME = "fwt-session-refresh";
// Calls that must never trigger a refresh: they are the session's own endpoints.
const NO_REFRESH_PATHS = ["/auth/login", "/auth/refresh", "/auth/logout"];

type FetchLike = (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>;

function readToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

/** The token's expiry (ms since epoch) from its `exp` claim, or null when unreadable. */
export function tokenExpiresAt(token: string | null): number | null {
  if (!token) return null;
  const part = token.split(".")[1];
  if (!part) return null;
  try {
    const json = atob(part.replace(/-/g, "+").replace(/_/g, "/"));
    const exp = JSON.parse(json).exp;
    return typeof exp === "number" ? exp * 1000 : null;
  } catch {
    return null;
  }
}

/** The bearer token a request was sent with, if any. */
export function bearerOf(headers: HeadersInit | undefined): string | null {
  if (!headers) return null;
  const value = new Headers(headers).get("Authorization");
  const match = value ? /^Bearer\s+(.+)$/i.exec(value) : null;
  return match ? match[1] : null;
}

/** Whether a 401 from this URL may be fixed by a refresh. */
export function mayRefresh(url: string): boolean {
  return url.includes("/api/") && !NO_REFRESH_PATHS.some((p) => url.includes(p));
}

/** The same request options with the new token, or null when the body can't be sent again. */
export function retryInit(init: RequestInit | undefined, token: string): RequestInit | null {
  if (init?.body instanceof ReadableStream) return null;
  const headers = new Headers(init?.headers);
  headers.set("Authorization", `Bearer ${token}`);
  return { ...init, headers };
}

let inFlight: Promise<string | null> | null = null;

async function withLock<T>(run: () => Promise<T>): Promise<T> {
  const locks = typeof navigator !== "undefined" ? navigator.locks : undefined;
  return locks ? locks.request(LOCK_NAME, run) : run();
}

/**
 * A fresh access token, or null when the session can't be renewed (the refresh cookie expired
 * or was revoked). `staleToken` is the token that failed: when another tab has already replaced
 * it, that token is used without a second refresh.
 */
export function refreshAccessToken(
  fetchImpl: FetchLike,
  staleToken: string | null,
  retryMs: number = REFRESH_RETRY_MS,
): Promise<string | null> {
  if (inFlight) return inFlight;
  inFlight = withLock(async () => {
    const renewedElsewhere = () => {
      const current = readToken();
      return current && current !== staleToken && (tokenExpiresAt(current) ?? 0) > Date.now()
        ? current
        : null;
    };
    const already = renewedElsewhere();
    if (already) return already;
    // keepalive: a navigation (a click on a link) must not cancel a refresh in flight. The
    // server rotates the cookie as soon as it answers; a cancelled request would leave the
    // browser with the old, now refused cookie.
    const send = () =>
      fetchImpl(REFRESH_URL, { method: "POST", credentials: "include", keepalive: true });
    let res = await send();
    if (res.status === 401) {
      // A refresh the previous page started may still be landing: the server has rotated the
      // cookie, and this request went out with the old one, which it refuses for 60 s without
      // ending the sign-in (seen in CI). Wait for the new cookie, then try once more.
      await new Promise((resolve) => setTimeout(resolve, retryMs));
      const other = renewedElsewhere();
      if (other) return other;
      res = await send();
    }
    if (!res.ok) return null;
    const data = await res.json();
    if (!data?.access_token) return null;
    try {
      localStorage.setItem(TOKEN_KEY, data.access_token);
      if (data.user) localStorage.setItem(USER_KEY, JSON.stringify(data.user));
    } catch {
      // storage blocked: the token still reaches the provider through the event
    }
    if (typeof window !== "undefined") {
      window.dispatchEvent(
        new CustomEvent(TOKEN_REFRESHED_EVENT, {
          detail: { token: data.access_token, user: data.user ?? null },
        }),
      );
    }
    return data.access_token as string;
  })
    .catch(() => null)
    .finally(() => {
      inFlight = null;
    });
  return inFlight;
}

/** The sign-in page, with the page to come back to. */
export function loginUrlWithReturn(path: string, search: string): string {
  const here = `${path}${search}`;
  if (!path || path === "/" || path.startsWith("/login")) return "/login";
  return `/login?next=${encodeURIComponent(here)}`;
}

/** Where to go after signing in: `next` when it is a page of this site, else the home page. */
export function safeNext(search: string): string {
  const next = new URLSearchParams(search).get("next");
  if (
    !next ||
    !next.startsWith("/") ||
    next.startsWith("//") ||
    next.startsWith("/\\") ||
    next.startsWith("/login")
  ) {
    return "/";
  }
  return next;
}
