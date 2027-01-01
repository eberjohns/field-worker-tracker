import type { Page } from "@playwright/test";
import { test, expect, USERS, PASSWORD, shot, settle } from "./fixtures";

// Audit FE-4: the web never renewed its 60-minute access token, so office users were signed
// out about once an hour, mid-form. Now a refused token is renewed through the refresh cookie
// and the call is sent again; only when that fails does the user go to sign-in, and then back
// to the page.
//
// Each test signs in on its own: a refresh rotates the cookie, and the saved sessions the other
// tests share must stay valid.
test.use({ storageState: { cookies: [], origins: [] } });

async function signIn(page: Page): Promise<void> {
  await page.getByPlaceholder(/ADMIN001|2701/).fill(USERS.admin);
  await page.locator('input[type="password"]').first().fill(PASSWORD);
  await page.getByRole("button", { name: /sign in|log in/i }).click();
  await page.waitForURL((url) => !url.pathname.startsWith("/login"));
}

test("session: an expired access token is renewed and the page keeps working", async ({ page }) => {
  await page.goto("/login");
  await signIn(page);
  await settle(page); // the landing page's calls are done before the token is swapped

  // The token the server now refuses, as after an hour; the refresh cookie is still valid.
  await page.evaluate(() => localStorage.setItem("fwt_token", "expired.token.value"));
  const refreshed = page.waitForResponse(
    (res) => res.url().includes("/api/v1/auth/refresh") && res.status() === 200,
  );
  await page.goto("/employees");
  await refreshed;
  await settle(page);

  await expect(page).toHaveURL(/\/employees$/);
  await expect(page.getByPlaceholder("Search by name or Tally ID...")).toBeVisible();
  const token = await page.evaluate(() => localStorage.getItem("fwt_token"));
  expect(token).not.toBe("expired.token.value");
  await shot(page, "75-session-renewed");
});

test("session: when it can't be renewed, signing in returns to the page", async ({ page }) => {
  await page.goto("/login");
  await signIn(page);

  // No refresh cookie either: the session is over.
  await page.context().clearCookies();
  await page.evaluate(() => localStorage.setItem("fwt_token", "expired.token.value"));
  await page.goto("/employees?status=active");

  await page.waitForURL(/\/login\?next=/);
  expect(new URL(page.url()).searchParams.get("next")).toBe("/employees?status=active");
  await shot(page, "76-session-ended-login");
  await signIn(page);
  await expect(page).toHaveURL(/\/employees\?status=active$/);
});

test("session: a renewal cut off by leaving the page doesn't sign the user out", async ({ page }) => {
  await page.goto("/login");
  await signIn(page);
  await settle(page);

  // A call meets the refused token and starts a renewal; the user leaves the page at once.
  await page.evaluate(() => {
    localStorage.setItem("fwt_token", "expired.token.value");
    void fetch("/api/v1/alerts", { headers: { Authorization: "Bearer expired.token.value" } });
  });
  await page.waitForRequest((req) => req.url().includes("/api/v1/auth/refresh"));
  await page.goto("/employees");
  await settle(page);

  await expect(page).toHaveURL(/\/employees$/);
  await expect(page.getByPlaceholder("Search by name or Tally ID...")).toBeVisible();
});
