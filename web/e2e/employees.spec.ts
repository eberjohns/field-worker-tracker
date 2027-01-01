import { test, expect, authFile, shot, settle } from "./fixtures";

test.use({ storageState: authFile("admin") });

test("admin creates an employee", async ({ page }) => {
  // A Tally ID no demo person has; unique per run, so a re-run on the same database works.
  const tally = `E2E${Date.now().toString().slice(-6)}`;
  await page.goto("/employees");
  await settle(page);
  await shot(page, "10-employees");

  await page.getByRole("button", { name: /Add Employee/ }).click();
  const form = page.locator("form").filter({ has: page.getByPlaceholder("e.g. 1205 or W_101") });
  await form.getByPlaceholder("e.g. 1205 or W_101").fill(tally);
  await form.getByPlaceholder("e.g. Ravi Varghese").fill("E2E Test Worker");
  // A worker lives in a camp: pick the first accommodation of the demo.
  const camp = form.locator("select").filter({ hasText: "None / Self Accommodation" });
  await camp.selectOption({ index: 1 });
  // The join date is required (owner, 22 Dec 2026): the form won't submit without it.
  const joinDate = form.getByLabel(/^Join Date/);
  await expect(joinDate).toHaveAttribute("required", "");
  await joinDate.fill("01/01/2026");
  await joinDate.press("Enter");
  await shot(page, "11-employee-create-form");
  await form.getByRole("button", { name: "Create Employee" }).click();

  await expect(page.getByText(/created|default password/i).first()).toBeVisible();
  await page.getByPlaceholder("Search by name or Tally ID...").fill(tally);
  await expect(page.getByText(tally).first()).toBeVisible();
  await shot(page, "12-employee-created");
});
