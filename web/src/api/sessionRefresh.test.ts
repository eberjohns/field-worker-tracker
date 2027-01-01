import { describe, it, beforeEach } from "node:test";
import assert from "node:assert/strict";
import {
  bearerOf,
  loginUrlWithReturn,
  mayRefresh,
  refreshAccessToken,
  retryInit,
  safeNext,
  tokenExpiresAt,
} from "./sessionRefresh";

function jwt(expSeconds: number): string {
  const b64 = (o: object) => btoa(JSON.stringify(o)).replace(/=+$/, "");
  return `${b64({ alg: "HS256" })}.${b64({ sub: "u1", exp: expSeconds })}.sig`;
}

let store: Record<string, string> = {};
beforeEach(() => {
  store = {};
  (globalThis as any).localStorage = {
    getItem: (k: string) => store[k] ?? null,
    setItem: (k: string, v: string) => {
      store[k] = v;
    },
    removeItem: (k: string) => {
      delete store[k];
    },
  };
});

describe("FE-4: keeping the web session alive", () => {
  it("reads the token's expiry", () => {
    assert.equal(tokenExpiresAt(jwt(1_800_000_000)), 1_800_000_000_000);
    assert.equal(tokenExpiresAt("not-a-token"), null);
    assert.equal(tokenExpiresAt(null), null);
  });

  it("finds the bearer token a call was sent with", () => {
    assert.equal(bearerOf({ Authorization: "Bearer abc" }), "abc");
    assert.equal(bearerOf(new Headers({ authorization: "bearer xyz" })), "xyz");
    assert.equal(bearerOf({ "Content-Type": "application/json" }), null);
    assert.equal(bearerOf(undefined), null);
  });

  it("never refreshes for the session's own endpoints", () => {
    assert.equal(mayRefresh("/api/v1/employees"), true);
    assert.equal(mayRefresh("/api/v1/auth/login"), false);
    assert.equal(mayRefresh("/api/v1/auth/refresh"), false);
    assert.equal(mayRefresh("/api/v1/auth/logout"), false);
    assert.equal(mayRefresh("https://maps.example.com/tile"), false);
  });

  it("retries with the new token and the same body", () => {
    const init = retryInit(
      { method: "POST", body: "{}", headers: { Authorization: "Bearer old", "X-A": "1" } },
      "new",
    );
    assert.ok(init);
    const headers = new Headers(init.headers);
    assert.equal(headers.get("Authorization"), "Bearer new");
    assert.equal(headers.get("X-A"), "1");
    assert.equal(init.body, "{}");
    assert.equal(init.method, "POST");
    assert.equal(retryInit({ body: new ReadableStream() }, "new"), null);
  });

  it("comes back to the page after signing in, and only to this site", () => {
    assert.equal(
      loginUrlWithReturn("/attendance", "?date=2027-01-02"),
      "/login?next=%2Fattendance%3Fdate%3D2027-01-02",
    );
    assert.equal(loginUrlWithReturn("/", ""), "/login");
    assert.equal(loginUrlWithReturn("/login", "?next=%2Fx"), "/login");
    assert.equal(safeNext("?next=%2Fattendance%3Fdate%3D2027-01-02"), "/attendance?date=2027-01-02");
    assert.equal(safeNext(""), "/");
    assert.equal(safeNext("?next=https%3A%2F%2Fevil.example"), "/");
    assert.equal(safeNext("?next=%2F%2Fevil.example"), "/");
    assert.equal(safeNext("?next=%2F%5Cevil.example"), "/");
    assert.equal(safeNext("?next=%2Flogin"), "/");
  });

  it("refreshes once for calls that fail together, and stores the new token", async () => {
    const fresh = jwt(Math.floor(Date.now() / 1000) + 3600);
    let calls = 0;
    const fetchImpl = async (url: RequestInfo | URL, init?: RequestInit) => {
      calls += 1;
      assert.equal(String(url), "/api/v1/auth/refresh");
      assert.equal(init?.credentials, "include");
      assert.equal(init?.keepalive, true); // survives a navigation

      await new Promise((r) => setTimeout(r, 5));
      return new Response(JSON.stringify({ access_token: fresh, user: { id: "u1" } }));
    };
    store.fwt_token = "expired";
    const results = await Promise.all([
      refreshAccessToken(fetchImpl, "expired"),
      refreshAccessToken(fetchImpl, "expired"),
      refreshAccessToken(fetchImpl, "expired"),
    ]);
    assert.deepEqual(results, [fresh, fresh, fresh]);
    assert.equal(calls, 1);
    assert.equal(store.fwt_token, fresh);
    assert.equal(store.fwt_user, JSON.stringify({ id: "u1" }));
  });

  it("uses a token another tab already renewed, without a second refresh", async () => {
    const renewed = jwt(Math.floor(Date.now() / 1000) + 3600);
    store.fwt_token = renewed;
    let calls = 0;
    const token = await refreshAccessToken(async () => {
      calls += 1;
      return new Response("{}", { status: 500 });
    }, "expired");
    assert.equal(token, renewed);
    assert.equal(calls, 0);
  });

  it("tries once more when a refresh cut off by the previous page is still landing", async () => {
    const fresh = jwt(Math.floor(Date.now() / 1000) + 3600);
    const answers = [
      new Response(JSON.stringify({ code: "TOKEN_EXPIRED" }), { status: 401 }),
      new Response(JSON.stringify({ access_token: fresh })),
    ];
    store.fwt_token = "expired";
    const token = await refreshAccessToken(async () => answers.shift()!, "expired", 1);
    assert.equal(token, fresh);
    assert.equal(answers.length, 0);
  });

  it("gives null when the session can't be renewed", async () => {
    store.fwt_token = "expired";
    let tries = 0;
    const token = await refreshAccessToken(
      async () => {
        tries += 1;
        return new Response(JSON.stringify({ code: "TOKEN_EXPIRED" }), { status: 401 });
      },
      "expired",
      1,
    );
    assert.equal(token, null);
    assert.equal(tries, 2); // refused, then once more
    const broken = await refreshAccessToken(async () => {
      throw new Error("offline");
    }, "expired");
    assert.equal(broken, null);
  });
});
