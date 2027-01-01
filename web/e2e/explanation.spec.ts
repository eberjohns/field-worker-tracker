import { test, expect, authFile, shot, settle } from "./fixtures";

// Client feedback, 22 Dec 2026: "Require supervisors to provide explanations whenever planned and
// actual working hours, start time, end time or break duration vary beyond permitted limits."
// Owner, 2 Jan 2027: 15 minutes each way by default; approval waits for the explanation.
test.use({ storageState: authFile("supervisor") });

test("supervisor explains a day beyond a permitted limit", async ({ page }) => {
  await page.goto("/attendance");
  await settle(page);
  await page.getByRole("button", { name: /Needs Review/ }).click();
  await settle(page);

  const rows = page.locator("tbody tr");
  await expect(rows.first()).toBeVisible();
  const count = Math.min(await rows.count(), 20);
  const prompt = page.getByTestId("explanation-prompt");
  let found = false;
  for (let i = 0; i < count && !found; i++) {
    await rows.nth(i).click();
    await page.getByRole("button", { name: /Review & Comments/ }).click();
    if (await prompt.isVisible()) {
      found = true;
    } else {
      await page.keyboard.press("Escape");
      await page.getByRole("button", { name: /close/i }).first().click().catch(() => {});
    }
  }
  expect(found, "a day in review beyond a permitted limit").toBe(true);
  await expect(prompt).toContainText(/limit 15 min/);
  // The comment type starts at Explanation.
  const form = page.locator("form").filter({ has: page.getByPlaceholder(/Explain late arrival/) });
  await expect(form.locator("select")).toHaveValue("EXPLANATION");
  await shot(page, "69-supervisor-explanation-prompt");
  await page.getByPlaceholder(/Explain late arrival/).fill("Water tanker late at the site (e2e).");
  await page.getByRole("button", { name: "Post" }).click();
  await expect(prompt).toBeHidden();
  await expect(page.getByText("Water tanker late at the site (e2e).").first()).toBeVisible();
  await shot(page, "70-supervisor-explanation-posted");
});
