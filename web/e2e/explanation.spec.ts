import fs from "node:fs";
import { test, expect, authFile, shot, settle } from "./fixtures";

// Client feedback, 22 Dec 2026: "Require supervisors to provide explanations whenever planned and
// actual working hours, start time, end time or break duration vary beyond permitted limits."
// Owner, 2 Jan 2027: 15 minutes each way by default; approval waits for the explanation.
test.use({ storageState: authFile("supervisor") });

const token = (role: "admin" | "supervisor"): string => {
  const state = JSON.parse(fs.readFileSync(authFile(role), "utf8")) as {
    origins: { localStorage: { name: string; value: string }[] }[];
  };
  const item = state.origins.flatMap((o) => o.localStorage).find((x) => x.name === "fwt_token");
  if (!item) throw new Error(`no saved token for ${role}`);
  return item.value;
};

const plus = (hhmm: string, minutes: number): string => {
  const [h, m] = hhmm.split(":").map(Number);
  const t = h * 60 + m + minutes;
  return `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`;
};

test("supervisor explains a day that started 40 minutes late", async ({ page }) => {
  await page.goto("/attendance");
  await settle(page);

  // One of the supervisor's days last week with a planned day shift (the demo leaves few in
  // review, so the test makes its own): the admin enters the times, the start 40 min late.
  const day = await page.evaluate(async (auth) => {
    const iso = (d: Date) => d.toISOString().slice(0, 10);
    const to = new Date(Date.now() - 86_400_000);
    const from = new Date(Date.now() - 6 * 86_400_000);
    const res = await fetch(`/api/v1/attendance?from_date=${iso(from)}&to_date=${iso(to)}&limit=200`, {
      headers: { Authorization: `Bearer ${auth}` },
    });
    const body = (await res.json()) as {
      items: {
        employee_id: string;
        tally_id: string;
        work_date: string;
        locked: boolean;
        current_calculation: { planned_first_site_start: string | null; planned_last_site_end: string | null } | null;
      }[];
    };
    return (
      body.items.find((r) => {
        const c = r.current_calculation;
        return !r.locked && c?.planned_first_site_start && c.planned_last_site_end && c.planned_last_site_end > c.planned_first_site_start;
      }) ?? null
    );
  }, token("supervisor"));
  expect(day, "a day of the supervisor's with planned times").not.toBeNull();
  const calc = day!.current_calculation!;
  const start = calc.planned_first_site_start!.slice(0, 5);
  const end = calc.planned_last_site_end!.slice(0, 5);
  const status = await page.evaluate(
    async ({ auth, body }) =>
      (
        await fetch("/api/v1/attendance/manual-times", {
          method: "POST",
          headers: { "Content-Type": "application/json", Authorization: `Bearer ${auth}` },
          body: JSON.stringify(body),
        })
      ).status,
    {
      auth: token("admin"),
      body: {
        employee_id: day!.employee_id,
        work_date: day!.work_date,
        first_site_entry: plus(start, 40),
        last_site_exit: end,
        reason: "e2e: the gate was locked in the morning",
      },
    },
  );
  expect(status).toBeLessThan(300);

  await page.reload();
  await settle(page);
  await page.getByRole("button", { name: /Needs Review/ }).click();
  await settle(page);
  const rows = page.locator("tbody tr").filter({ hasText: day!.tally_id });
  await expect(rows.first()).toBeVisible();
  const prompt = page.getByTestId("explanation-prompt");
  const count = await rows.count();
  let found = false;
  for (let i = 0; i < count && !found; i++) {
    await rows.nth(i).click();
    await page.getByRole("button", { name: /Review & Comments/ }).click();
    if (await prompt.isVisible()) found = true;
    else await page.keyboard.press("Escape");
  }
  expect(found, "the day asks for an explanation").toBe(true);
  await expect(prompt).toContainText(/started 40 min late \(limit 15 min\)/);
  // The comment type starts at Explanation.
  const form = page.locator("form").filter({ has: page.getByPlaceholder(/Explain late arrival/) });
  await expect(form.locator("select")).toHaveValue("EXPLANATION");
  await shot(page, "69-supervisor-explanation-prompt");
  await page.getByPlaceholder(/Explain late arrival/).fill("Gate locked until the client's guard came (e2e).");
  await page.getByRole("button", { name: "Post" }).click();
  await expect(prompt).toBeHidden();
  await expect(page.getByText("Gate locked until the client's guard came (e2e).").first()).toBeVisible();
  await shot(page, "70-supervisor-explanation-posted");
});
