import { test, expect, authFile, shot, settle } from "./fixtures";

// Client feedback, 22 Dec 2026: "Restrict incompatible role and designation combinations by
// automatically disabling irrelevant options. For example, when creating an Engineer or Admin
// profile, the 'Designated Driver' option should be disabled." Owner, 2 Jan 2027: drivers are
// Workers, Supervisors and Superintendents; each designation lists the roles it fits.
test.use({ storageState: authFile("admin") });

test("new employee: the role limits the designations and the driver option", async ({ page }) => {
  // Settings › Managed Lists: each designation shows its roles (seed defaults).
  await page.goto("/settings?tab=lists");
  await settle(page);
  await expect(page.getByLabel("Worker for Team Leader")).toBeChecked();
  await expect(page.getByLabel("Engineer for Team Leader")).not.toBeChecked();
  await expect(page.getByLabel("Engineer for Landscaping Engineer")).toBeChecked();
  await shot(page, "66-designation-roles");

  await page.goto("/employees");
  await settle(page);
  await page.getByRole("button", { name: /Add Employee/ }).click();
  const form = page.locator("form").filter({ has: page.getByPlaceholder("e.g. 1205 or W_101") });
  const role = form.locator("select").filter({ has: page.locator('option[value="ENGINEER"]') }).first();
  const designation = form.locator("#create-designation");
  const driver = form.getByTestId("create-is-driver");

  // Worker: worker designations, the driver option on.
  await role.selectOption("WORKER");
  await expect(designation.locator('option:text-is("Gardener Helper")')).toHaveCount(1);
  await expect(designation.locator('option:text-is("Landscaping Engineer")')).toHaveCount(0);
  await designation.selectOption("Gardener Helper");
  await expect(driver).toBeEnabled();
  await driver.check();

  // Engineer: the worker designation and the driver flag are cleared; driver disabled.
  await role.selectOption("ENGINEER");
  await expect(designation).toHaveValue("");
  await expect(designation.locator('option:text-is("Landscaping Engineer")')).toHaveCount(1);
  await expect(designation.locator('option:text-is("Gardener Helper")')).toHaveCount(0);
  await expect(driver).toBeDisabled();
  await expect(driver).not.toBeChecked();
  await expect(form.getByText("An Engineer can't be a designated driver.")).toBeVisible();
  await shot(page, "67-engineer-no-driver");
});
