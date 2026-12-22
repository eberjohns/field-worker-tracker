import { test, expect, authFile, shot, settle } from "./fixtures";

// The Admin drafts last month's payroll (the demo plays the whole of it) and approves it.
// Approving locks the month, so the suite expects a freshly prepared database (e2e/README.md).
test.use({ storageState: authFile("admin") });

test("admin drafts and approves a payroll month", async ({ page }) => {
  test.setTimeout(240_000);
  await page.goto("/payroll");
  await settle(page);
  await shot(page, "30-payroll");

  await page.getByRole("button", { name: /Generate Draft Run/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("Generate Monthly Payroll Draft")).toBeVisible();
  await shot(page, "31-payroll-generate");
  await expect(
    dialog.getByText(/is approved and final/),
    "last month is already approved: prepare a fresh database (e2e/README.md)",
  ).toHaveCount(0);
  await dialog.getByRole("button", { name: "Generate Draft", exact: true }).click();

  // The draft is built by a background job; the run then shows with its records.
  const approveButton = page.getByRole("button", { name: /Approve Payroll/ });
  await expect(approveButton).toBeVisible({ timeout: 180_000 });
  await settle(page);
  await expect(page.getByText("DRAFT").first()).toBeVisible();
  await shot(page, "32-payroll-draft");

  await approveButton.click();
  await page.getByPlaceholder("Type APPROVE").fill("APPROVE");
  await shot(page, "33-payroll-approve");
  const approved = page.waitForResponse(
    (r) => /\/api\/v1\/payroll\/runs\/[^/]+\/approve/.test(r.url()) && r.request().method() === "POST",
  );
  await page.getByRole("button", { name: "Confirm Approval" }).click();
  expect((await approved).status()).toBeLessThan(300);
  await expect(page.getByText("APPROVED").first()).toBeVisible();
  await expect(approveButton).toHaveCount(0);
  await settle(page);
  await shot(page, "34-payroll-approved");
});
