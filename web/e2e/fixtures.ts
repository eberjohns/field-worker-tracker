import { test as base, expect, type Page } from "@playwright/test";
import path from "node:path";

/** The demo's web users (runbook 07 §5), prepared by tools/e2e/prepare_demo.py. */
export const PASSWORD = process.env.FW_E2E_PASSWORD ?? "E2e-Pass-2026!";
export const USERS = {
  admin: "ADMIN001",
  engineer: "2901",
  superintendent: "2801",
  supervisor: "2701",
} as const;
export type Role = keyof typeof USERS;
export const authFile = (role: Role) => path.join("test-results", ".auth", `${role}.json`);

/** Console messages that are not the app's fault. Keep this list short and explained. */
const IGNORED_CONSOLE = [
  // The browser logs every non-2xx fetch; the app shows those itself, and the tests check the
  // screen. A 5xx is still caught by the response check below.
  /Failed to load resource: the server responded with a status of 4\d\d/,
];

/**
 * Every test gets a page that records console errors, uncaught page errors and API 5xx
 * responses, and fails the test if there were any.
 */
export const test = base.extend<{ page: Page }>({
  page: async ({ page }, use, testInfo) => {
    const problems: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() !== "error") return;
      const text = msg.text();
      if (IGNORED_CONSOLE.some((re) => re.test(text))) return;
      problems.push(`console error: ${text}`);
    });
    page.on("pageerror", (err) => problems.push(`page error: ${err.message}`));
    page.on("response", (res) => {
      if (res.url().includes("/api/") && res.status() >= 500) {
        problems.push(`API ${res.status()}: ${res.request().method()} ${res.url()}`);
      }
    });
    await use(page);
    if (problems.length) {
      await testInfo.attach("browser problems", { body: problems.join("\n") });
    }
    expect(problems, "console errors, page errors or API 5xx during the test").toEqual([]);
  },
});
export { expect };

/** A full-page screenshot kept as a CI artifact: test-results/screens/<name>.png. */
export async function shot(page: Page, name: string): Promise<void> {
  await page.screenshot({ path: path.join("test-results", "screens", `${name}.png`), fullPage: true });
}

/** Waits until no request has been in flight for a moment (pages load in several calls). */
export async function settle(page: Page): Promise<void> {
  await page.waitForLoadState("networkidle");
}
