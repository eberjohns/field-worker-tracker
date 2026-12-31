import { test, expect, authFile, shot, settle } from "./fixtures";

// Client feedback, 22 Dec 2026: downloading the Daily Attendance report in Excel answered
// "An unexpected error occurred". A bad date now gets a clear message, never a 500.
test.use({ storageState: authFile("admin") });

async function typeDate(page: import("@playwright/test").Page, label: string, value: string) {
  const input = page.getByLabel(label, { exact: true });
  await input.fill(value);
  await input.press("Enter");
}

test("reports: a bad date range gets a clear message, never an unexpected error", async ({ page }) => {
  await page.goto("/reports");
  await settle(page);
  await page.getByRole("button", { name: /Daily Attendance Report/ }).first().click();
  const excel = page.getByRole("button", { name: "Export Excel" });

  // Attendance history can't start in the future: the server says why (422), on the page.
  await typeDate(page, "To Date", "31/01/2030");
  await typeDate(page, "From Date", "25/01/2030");
  const refused = page.waitForResponse(
    (r) => r.url().includes("/api/v1/reports/daily-attendance/export") && r.request().method() === "POST",
  );
  await excel.click();
  expect((await refused).status()).toBe(422);
  await expect(page.getByText(/There is no attendance yet/)).toBeVisible();
  await expect(page.getByText(/unexpected error/i)).toHaveCount(0);
  await shot(page, "52-report-future-date");

  // From after To: the page says so and the buttons wait for a valid range.
  await typeDate(page, "To Date", "01/01/2030");
  await expect(page.getByText("The From date is after the To date.")).toBeVisible();
  await expect(excel).toBeDisabled();
  await expect(page.getByRole("button", { name: "Run Preview" })).toBeDisabled();
  await shot(page, "53-report-reversed-dates");
});
