import React, { createContext, useContext, useState, useEffect } from "react";
import { clearApiCache, isCacheBustingWrite, markAllStale } from "../api/apiCache";
import { problemFromBody, ApiError } from "../ui";
import {
  REFRESH_AHEAD_MS,
  TOKEN_KEY,
  TOKEN_REFRESHED_EVENT,
  USER_KEY,
  bearerOf,
  loginUrlWithReturn,
  mayRefresh,
  refreshAccessToken,
  retryInit,
  tokenExpiresAt,
} from "../api/sessionRefresh";

export interface UserProfile {
  id: string;
  employee_id: string | null;
  username: string;
  role: "ADMIN" | "ENGINEER" | "SUPERINTENDENT" | "SUPERVISOR" | "WORKER";
  is_active: boolean;
  must_change_password: boolean;
  version: number;
}

interface AuthContextType {
  user: UserProfile | null;
  token: string | null;
  login: (username: string, password: string) => Promise<{ must_change_password: boolean }>;
  changePassword: (currentPassword: string, newPassword: string) => Promise<void>;
  logout: () => Promise<void>;
  isAuthenticated: boolean;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

const API_BASE_URL = (import.meta.env.VITE_API_URL || "").replace(/\/$/, "");

// Global fetch interceptor for base URL routing and 401 Unauthorized responses
if (typeof window !== "undefined" && !(window as any).__fwt_fetch_interceptor_installed) {
  (window as any).__fwt_fetch_interceptor_installed = true;
  const originalFetch = window.fetch;
  window.fetch = async (...args) => {
    if (API_BASE_URL) {
      if (typeof args[0] === "string" && args[0].startsWith("/api/")) {
        args[0] = `${API_BASE_URL}${args[0]}`;
      } else if (args[0] instanceof Request && args[0].url.startsWith("/api/")) {
        args[0] = new Request(`${API_BASE_URL}${args[0].url}`, args[0]);
      }
    }
    let response = await originalFetch(...args);
    if (response.status === 401) {
      // FE-4: the access token expired. Renew it through the refresh cookie and send the call
      // again once, so the page and its unsaved form stay as they are.
      const req = args[0];
      const url = typeof req === "string" ? req : req instanceof Request ? req.url : String(req);
      const init = args[1];
      const sentToken = bearerOf(init?.headers);
      if (typeof req === "string" && sentToken && mayRefresh(url)) {
        const fresh = await refreshAccessToken(originalFetch, sentToken);
        const again = fresh ? retryInit(init, fresh) : null;
        if (again) response = await originalFetch(req, again);
      }
    }
    {
      const req = args[0];
      const url = typeof req === "string" ? req : req instanceof Request ? req.url : String(req);
      const method = args[1]?.method ?? (req instanceof Request ? req.method : "GET");
      if (isCacheBustingWrite(method, url, response.ok)) markAllStale();
    }
    if (response.status === 403) {
      // The server refuses every call but the password change while the account is still on
      // the company default password (audit 2026-12-01 C1; owner 7 Dec 2026): show the
      // change screen.
      const body = await response
        .clone()
        .json()
        .catch(() => null);
      if (body?.code === "PASSWORD_CHANGE_REQUIRED") {
        window.dispatchEvent(new CustomEvent("fwt:password-change-required"));
      }
    }
    if (response.status === 401) {
      const url = typeof args[0] === "string" ? args[0] : (args[0] as Request).url;
      if (!url.includes("/auth/login") && !url.includes("/auth/refresh")) {
        // The refresh failed too: the session is over (30 days, signed out elsewhere, or
        // revoked). Back to sign-in, then to this page (FE-4).
        clearApiCache();
        localStorage.removeItem(TOKEN_KEY);
        localStorage.removeItem(USER_KEY);
        window.dispatchEvent(new CustomEvent("fwt:unauthorized"));
        if (window.location.pathname !== "/login") {
          window.location.href = loginUrlWithReturn(
            window.location.pathname,
            window.location.search,
          );
        }
      }
    }
    return response;
  };
}

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<UserProfile | null>(() => {
    const saved = localStorage.getItem("fwt_user");
    return saved ? JSON.parse(saved) : null;
  });
  const [token, setToken] = useState<string | null>(() => localStorage.getItem("fwt_token"));

  useEffect(() => {
    const handleUnauthorized = () => {
      setToken(null);
      setUser(null);
    };
    const handlePasswordChangeRequired = () => {
      setUser((u) => (u && !u.must_change_password ? { ...u, must_change_password: true } : u));
    };
    const handleRefreshed = (e: Event) => {
      const detail = (e as CustomEvent<{ token: string; user: UserProfile | null }>).detail;
      setToken(detail.token);
      if (detail.user) setUser(detail.user);
    };
    // Another tab renewed the session (or signed out): follow it.
    const handleStorage = (e: StorageEvent) => {
      if (e.key !== TOKEN_KEY) return;
      setToken(e.newValue);
      if (!e.newValue) setUser(null);
    };
    window.addEventListener("fwt:unauthorized", handleUnauthorized);
    window.addEventListener("fwt:password-change-required", handlePasswordChangeRequired);
    window.addEventListener(TOKEN_REFRESHED_EVENT, handleRefreshed);
    window.addEventListener("storage", handleStorage);
    return () => {
      window.removeEventListener("fwt:unauthorized", handleUnauthorized);
      window.removeEventListener("fwt:password-change-required", handlePasswordChangeRequired);
      window.removeEventListener(TOKEN_REFRESHED_EVENT, handleRefreshed);
      window.removeEventListener("storage", handleStorage);
    };
  }, []);

  // FE-4: renew the token shortly before it expires, so calls rarely meet a 401 at all.
  useEffect(() => {
    const expiresAt = tokenExpiresAt(token);
    if (!token || expiresAt === null) return;
    const wait = Math.max(0, expiresAt - REFRESH_AHEAD_MS - Date.now());
    const timer = window.setTimeout(() => {
      void refreshAccessToken(window.fetch.bind(window), token);
    }, wait);
    return () => window.clearTimeout(timer);
  }, [token]);

  useEffect(() => {
    if (user) {
      localStorage.setItem("fwt_user", JSON.stringify(user));
    } else {
      localStorage.removeItem("fwt_user");
    }
  }, [user]);

  useEffect(() => {
    if (token) {
      localStorage.setItem("fwt_token", token);
    } else {
      localStorage.removeItem("fwt_token");
    }
  }, [token]);

  const login = async (username: string, password: string) => {
    const res = await fetch("/api/v1/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new ApiError(problemFromBody(null, err, "Login failed"));
    }

    const data = await res.json();
    clearApiCache();
    localStorage.setItem("fwt_token", data.access_token);
    localStorage.setItem("fwt_user", JSON.stringify(data.user));
    setToken(data.access_token);
    setUser(data.user);
    return { must_change_password: data.must_change_password };
  };

  const changePassword = async (currentPassword: string, newPassword: string) => {
    if (!token) throw new Error("Not authenticated");
    const res = await fetch("/api/v1/auth/change-password", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({
        current_password: currentPassword,
        new_password: newPassword,
      }),
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new ApiError(problemFromBody(null, err, "Password change failed"));
    }

    const updatedUser = await res.json();
    setUser(updatedUser);
  };

  const logout = async () => {
    if (token) {
      await fetch("/api/v1/auth/logout", {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
      }).catch((err) => {
        console.warn("Logout request failed or server unreachable", err);
      });
    }
    clearApiCache();
    setToken(null);
    setUser(null);
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        token,
        login,
        changePassword,
        logout,
        isAuthenticated: !!token && !!user,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return context;
};

