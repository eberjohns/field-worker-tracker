import { test, expect, authFile, shot, settle } from "./fixtures";

// Client feedback, 22 Dec 2026: "3+ days escalated only" showed visits under 3 days. The demo's
// P6 crew leaves open visits on D-1 (2 days old, not escalated) and D-9 (escalated); runbook 07.
test.use({ storageState: authFile("admin") });

test("pending visits: the escalated-only filter keeps only escalated visits", async ({ page }) => {
  await page.goto("/pending-visits");
  await settle(page);
  const rows = page.locator("tbody tr");
  await expect(rows.first()).toBeVisible();
  await shot(page, "50-pending-visits");

  // The label shows the setting (pending_visit_escalation_days, 3 in the demo).
  const filter = page.getByLabel(/^\d+\+ Days Escalated Only$/);
  await expect(filter).toBeVisible();
  const days = Number((await page.getByText(/^\d+\+ Days Escalated Only$/).innerText()).split("+")[0]);
  const loaded = page.waitForResponse(
    (r) => r.url().includes("/api/v1/pending-visits?") && r.url().includes("escalated_only=true"),
  );
  await filter.check();
  await loaded;
  await settle(page);
  await shot(page, "51-pending-visits-escalated-only");

  const count = await rows.count();
  expect(count, "the demo has escalated visits").toBeGreaterThan(0);
  for (let i = 0; i < count; i++) {
    const row = rows.nth(i);
    await expect(row.getByText("Escalated", { exact: true })).toBeVisible();
    await expect(row.getByText("OPEN", { exact: true })).toBeVisible();
    const age = Number((await row.getByText(/^\d+d$/).innerText()).replace("d", ""));
    expect(age, "an escalated visit is at least the setting's days old").toBeGreaterThanOrEqual(days);
  }
});
