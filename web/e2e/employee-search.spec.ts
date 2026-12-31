import { test, expect, authFile, shot, settle } from "./fixtures";

// Client feedback, 22 Dec 2026: "Improve the search bar width, appearance and clear-search
// functionality." The search now has its own full-width line and a clear (x) button; Esc clears.
test.use({ storageState: authFile("admin") });

test("employees: a wide search box that clears with its button or Esc", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/employees");
  await settle(page);
  const search = page.getByRole("searchbox", { name: "Search employees" });
  await expect(search).toBeVisible();

  // Wide: most of the content area, not squeezed between the filters.
  const main = (await page.locator("main").boundingBox()) ?? { width: 1280 };
  const box = (await search.boundingBox())!;
  expect(box.width, "the search box is wide").toBeGreaterThan(main.width * 0.6);
  await shot(page, "59-employee-search");

  const rows = page.locator("tbody tr");
  const all = await rows.count();
  // Search for a person in the list by Tally ID: the first worker row's second cell (after the
  // checkbox), which starts with the supervisor group's "└".
  const first = rows.filter({ has: page.locator("td:nth-child(3)") }).first();
  const name = (await first.locator("td").nth(1).innerText()).replace(/[^\p{L}\p{N}_-]+/gu, " ").trim();
  expect(name, "a Tally ID to search for").not.toBe("");
  await search.fill(name);
  await expect(rows.filter({ hasText: name }).first()).toBeVisible();
  const clear = page.getByRole("button", { name: "Clear search" });
  await expect(clear).toBeVisible();
  await shot(page, "60-employee-search-filled");

  await clear.click();
  await expect(search).toHaveValue("");
  await expect(clear).toHaveCount(0);
  await expect(search).toBeFocused();
  await expect.poll(() => rows.count()).toBe(all);

  await search.fill("no such person zzz");
  await search.press("Escape");
  await expect(search).toHaveValue("");
});
