import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end tests (plan item 0.4; e2e/README.md). They run against a whole stack filled with
 * the demo data: in CI the docker stack (.github/workflows/e2e.yml), locally any web address
 * given as E2E_BASE_URL. Screenshots of every main screen go to test-results/screens/, which CI
 * keeps as an artifact. A console error or an uncaught page error fails the test (e2e/fixtures.ts).
 */
export default defineConfig({
  testDir: "./e2e",
  outputDir: "./test-results/artifacts",
  // One database shared by every test: one at a time, in file order.
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: 0,
  timeout: 90_000,
  expect: { timeout: 20_000 },
  reporter: [["list"], ["html", { outputFolder: "./test-results/report", open: "never" }]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:5173",
    viewport: { width: 1440, height: 900 },
    locale: "en-GB",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    actionTimeout: 20_000,
    navigationTimeout: 60_000,
  },
  projects: [
    { name: "setup", testMatch: /auth\.setup\.ts/ },
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } },
      dependencies: ["setup"],
    },
  ],
});
