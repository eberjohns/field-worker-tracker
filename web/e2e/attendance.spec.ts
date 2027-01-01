import { test, expect, authFile, shot, settle } from "./fixtures";

// Engineer 2901 reviews a day from their own crew chain (DEC-10, DEC-57). The demo leaves the
// last 7 days waiting for review (runbook 07 §4 step 6), inside the page's default range.
test.use({ storageState: authFile("engineer") });

test("engineer approves an attendance day", async ({ page }) => {
  await page.goto("/attendance");
  await settle(page);
  await page.getByRole("button", { name: /Needs Review/ }).click();
  await settle(page);
  await shot(page, "20-attendance-needs-review");

  const rows = page.locator("tbody tr");
  await expect(rows.first()).toBeVisible();
  const count = Math.min(await rows.count(), 15);
  const approve = page.getByRole("button", { name: "Approve", exact: true });
  const wait = page.getByRole("status").filter({ hasText: /Can be decided from/ });
  let opened = false;
  let waited = false;
  for (let i = 0; i < count && !opened; i++) {
    await rows.nth(i).click();
    await page.getByRole("button", { name: /Review & Comments/ }).click();
    // A day outside the engineer's crew chain is read-only, and a day before its scheduled end
    // plus grace can't be decided yet (client feedback, 22 Dec 2026): try the next one.
    const needs = page.getByTestId("explanation-needed");
    if ((await approve.isVisible()) && (await needs.isVisible())) {
      // Beyond a permitted limit (owner, 2 Jan 2027): approval waits for an explanation, which
      // the supervisor or anyone above them (this engineer) writes.
      await expect(approve).toBeDisabled();
      await shot(page, "68-attendance-explanation-needed");
      await page.getByPlaceholder(/Explain late arrival/).fill("Traffic at the site gate (e2e).");
      await page.getByRole("button", { name: "Post" }).click();
      await expect(needs).toBeHidden();
    }
    if ((await approve.isVisible()) && (await approve.isEnabled())) {
      opened = true;
    } else {
      if (await approve.isVisible()) {
        // Today's day, still running: the drawer says from when it can be decided.
        await expect(wait).toBeVisible();
        await expect(page.getByRole("button", { name: "Reject", exact: true })).toBeDisabled();
        if (!waited) await shot(page, "23-attendance-day-not-over");
        waited = true;
      }
      await page.keyboard.press("Escape");
      await page.getByRole("button", { name: /close/i }).first().click({ trial: false }).catch(() => {});
    }
  }
  expect(opened, "a day the engineer may decide").toBe(true);
  await page.getByPlaceholder(/Decision comment/).fill("Checked with the supervisor (e2e).");
  await shot(page, "21-attendance-decision");
  const decided = page.waitForResponse(
    (r) => /\/api\/v1\/attendance\/[^/]+\/decisions$/.test(r.url()) && r.request().method() === "POST",
  );
  await approve.click();
  expect((await decided).status()).toBeLessThan(300);
  await expect(page.getByText("Current: APPROVED")).toBeVisible();
  // The decision with the approver's name, designation, time and comment (client feedback,
  // 22 Dec 2026): it used to show nowhere, and the comments said "User".
  const decisions = page.getByTestId("attendance-decisions");
  await expect(decisions.getByText("Approved", { exact: true }).first()).toBeVisible();
  await expect(decisions.getByText("Checked with the supervisor (e2e).").first()).toBeVisible();
  await expect(decisions.getByText(/^by /).first()).not.toContainText("Reviewer");
  await expect(decisions.getByText(/ · /).first()).toBeVisible();
  await shot(page, "22-attendance-approved");
});
