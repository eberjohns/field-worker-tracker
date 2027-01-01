import { test, expect, authFile, shot, settle } from "./fixtures";

// Client feedback, 22 Dec 2026: "Make accommodation selection optional for Engineers and other
// roles that do not require location tracking." Owner, 2 Jan 2027: a new Worker needs an answer
// (a camp or Self accommodation); other roles may leave it.
test.use({ storageState: authFile("admin") });

test("new employee: accommodation is required for a worker, optional for an engineer", async ({ page }) => {
  await page.goto("/employees");
  await settle(page);
  await page.getByRole("button", { name: /Add Employee/ }).click();
  const form = page.locator("form").filter({ has: page.getByPlaceholder("e.g. 1205 or W_101") });
  const camp = form.locator("#create-accommodation");
  const role = form.locator("select").filter({ has: page.locator('option[value="ENGINEER"]') }).first();

  await role.selectOption("WORKER");
  await expect(camp).toHaveAttribute("required", "");
  await expect(form.locator('label[for="create-accommodation"]')).toContainText("*");
  await expect(camp.locator("option").first()).toHaveText("Choose a camp or Self accommodation");

  await role.selectOption("ENGINEER");
  await expect(camp).not.toHaveAttribute("required", "");
  await expect(form.locator('label[for="create-accommodation"]')).toContainText("(optional)");
  await expect(camp.locator("option").first()).toHaveText("None");
  await shot(page, "65-engineer-accommodation-optional");
});
