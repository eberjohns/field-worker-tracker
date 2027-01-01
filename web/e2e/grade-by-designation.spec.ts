import { test, expect, authFile, shot, settle } from "./fixtures";

// Client feedback, 22 Dec 2026: "Automatically filter the available grade codes based on the
// selected Trade/Designation, displaying only the assigned grade and its adjacent grades. For
// example, if Team Leader is mapped to G3, the dropdown should display only G2, G3 and G4."
test.use({ storageState: authFile("admin") });

const levelOf = (code: string) => /^G(\d{1,2})/.exec(code)?.[1];

test("grade codes are filtered by the designation's grade level", async ({ page }) => {
  // Settings › Managed Lists: Team Leader is G3 (the confirmed default); choosing it again is a no-op.
  await page.goto("/settings?tab=lists");
  await settle(page);
  const level = page.getByLabel("Grade level for Team Leader");
  await expect(level).toBeVisible();
  await level.selectOption("G3");
  await expect(page.getByText(/Team Leader is now G3/)).toBeVisible();
  await shot(page, "63-designation-grade-level");

  // New employee: choose Team Leader; the grade dropdown offers only G2, G3 and G4.
  await page.goto("/employees");
  await settle(page);
  await page.getByRole("button", { name: /Add Employee/ }).click();
  const form = page.locator("form").filter({ has: page.getByPlaceholder("e.g. 1205 or W_101") });
  const designation = form.locator("select").filter({ has: page.locator('option:text-is("Team Leader")') }).first();
  await designation.selectOption("Team Leader");
  await expect(form.getByTestId("grade-by-designation")).toHaveText(/Team Leader is G3: showing G2–G4/);
  const grade = form.locator("select").filter({ has: page.locator('option:text-is("None / Unassigned")') }).first();
  const codes = (await grade.locator("option").allTextContents()).filter((t) => /^G\d/.test(t));
  expect(codes.length).toBeGreaterThan(0);
  expect(codes.map(levelOf)).toContain("3");
  for (const c of codes) expect(["2", "3", "4"]).toContain(levelOf(c));
  await shot(page, "64-employee-grade-filtered");

  // Cleared, it offers every grade; then back to the confirmed G3 (owner, 2 Jan 2027).
  await page.goto("/settings?tab=lists");
  await settle(page);
  await page.getByLabel("Grade level for Team Leader").selectOption("");
  await expect(page.getByText(/Team Leader offers every grade again/)).toBeVisible();
  await page.getByLabel("Grade level for Team Leader").selectOption("G3");
  await expect(page.getByText(/Team Leader is now G3/)).toBeVisible();
});
