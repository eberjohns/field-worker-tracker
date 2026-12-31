import { test, expect, authFile, shot, settle } from "./fixtures";

// Client feedback, 22 Dec 2026: "Deactivated accommodations should remain visible, with an option
// to reactivate them." The Accommodations tab has an Active / Deactivated / All switch with counts,
// a line saying how many are hidden, a "Deactivated" badge, and a Reactivate button (Admin).
test.use({ storageState: authFile("admin") });

test("accommodations: a deactivated one stays visible and can be reactivated", async ({ page }) => {
  await page.goto("/worksites?tab=accommodations");
  await settle(page);
  // Every accommodation, with or without a boundary.
  await page.locator("select").filter({ has: page.locator('option[value="UNSET"]') }).selectOption("ALL");
  const status = page.getByRole("radiogroup", { name: "Accommodation status" });
  await expect(status).toBeVisible();

  const rows = page.locator('tbody tr[data-status="active"]');
  await expect(rows.first()).toBeVisible();

  // With employees living there, Deactivate is off and says why (owner, 1 Jan 2027).
  const lived = rows.filter({ has: page.locator('[data-testid="resident-count"]:not(:text-is("0"))') }).first();
  if (await lived.count()) {
    await expect(lived.getByRole("button", { name: "Deactivate" })).toBeDisabled();
    await expect(lived.getByRole("button", { name: "Deactivate" })).toHaveAttribute("title", /move them to another accommodation first/);
  }

  // An empty accommodation for this test, so no one has to move.
  const code = `E2E-${Date.now().toString(36).toUpperCase()}`;
  const made = await page.evaluate(async (c) => {
    const res = await fetch("/api/v1/accommodations", {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${localStorage.getItem("fwt_token")}` },
      body: JSON.stringify({ accommodation_code: c, name: `E2E camp ${c}` }),
    });
    return res.status;
  }, code);
  expect(made).toBe(201);
  await page.reload();
  await settle(page);
  await page.locator("select").filter({ has: page.locator('option[value="UNSET"]') }).selectOption("ALL");
  const row = rows.filter({ hasText: code });
  await expect(row).toBeVisible();
  await expect(row.getByTestId("resident-count")).toHaveText("0");

  // Deactivate it: it leaves the Active list, and the page says one more is hidden.
  await row.getByRole("button", { name: "Deactivate" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Deactivate" }).click();
  const byCode = (state: string) => page.locator(`tbody tr[data-status="${state}"]`).filter({ hasText: code });
  await expect(byCode("active")).toHaveCount(0);
  await expect(page.getByText(/deactivated accommodations? (is|are) hidden/)).toBeVisible();

  // Deactivated: it is listed, marked, and offers Reactivate.
  await status.getByRole("radio", { name: /^Deactivated \(\d+\)$/ }).click();
  const off = byCode("deactivated");
  await expect(off).toBeVisible();
  await expect(off.getByText("Deactivated", { exact: true })).toBeVisible();
  await shot(page, "61-accommodation-deactivated");

  // All: active and deactivated together.
  await status.getByRole("radio", { name: /^All \(\d+\)$/ }).click();
  await expect(off).toBeVisible();
  await expect(rows.first()).toBeVisible();

  // Reactivate it: back in the Active list.
  await off.getByRole("button", { name: "Reactivate" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Reactivate" }).click();
  await expect(byCode("active")).toBeVisible();
  await status.getByRole("radio", { name: /^Active \(\d+\)$/ }).click();
  await expect(byCode("active")).toBeVisible();
  await shot(page, "62-accommodation-reactivated");
});
