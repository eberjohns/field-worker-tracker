import { test, expect, authFile, shot, settle } from "./fixtures";
import type { Locator, Page } from "@playwright/test";

// Client feedback, 22 Dec 2026: "Horizontal scrollbars are currently available only at the
// bottom of lengthy tables. Provide fixed table headers and columns." A long list now scrolls
// inside the window (its sideways scrollbar on screen), with the header row and the first
// column fixed.
test.use({ storageState: authFile("admin") });

async function checkSticky(page: Page, box: Locator, name: string, firstCol = 1) {
  await expect(box, `${name}: the table scrolls in its own box`).toBeVisible();
  const viewport = page.viewportSize()!;
  // The box is never taller than the window: scrolled to it, the whole box (and its sideways
  // scrollbar) is on screen, however long the list. Before, the box was as tall as the list.
  await box.evaluate((el) => el.scrollIntoView({ block: "start" }));
  const area = (await box.boundingBox())!;
  expect(area.height, `${name}: the box fits the window`).toBeLessThanOrEqual(viewport.height);
  expect(area.y + area.height, `${name}: its scrollbar is on screen`).toBeLessThanOrEqual(viewport.height + 1);

  // The top header row (Attendance has two, kept together).
  const header = box.locator("thead tr").first().locator("th").first();
  // A worker row (Employees also has supervisor group rows: one cell across the table).
  const cell = box.locator("tbody tr:has(> td:nth-child(3))").first().locator("td").nth(firstCol);
  const scroll = await box.evaluate((el) => ({
    down: el.scrollHeight > el.clientHeight,
    across: el.scrollWidth > el.clientWidth,
  }));
  if (scroll.down) {
    await box.evaluate((el) => (el.scrollTop = 300));
    const h = (await header.boundingBox())!;
    expect(Math.abs(h.y - area.y), `${name}: the header row stays at the top`).toBeLessThanOrEqual(2);
  }
  if (scroll.across) {
    await box.evaluate((el) => (el.scrollLeft = 400));
    await box.evaluate((el) => (el.scrollTop = 0));
    const c = (await cell.boundingBox())!;
    // At the left edge (Employees: after the 3rem checkbox column).
    expect(Math.abs(c.x - (area.x + firstCol * 48)), `${name}: the first column stays at the left`).toBeLessThanOrEqual(2);
  }
  test.info().annotations.push({ type: name, description: `scrolls down: ${scroll.down}, across: ${scroll.across}` });
  return scroll;
}

test("long tables keep their header row and first column in view", async ({ page }) => {
  await page.setViewportSize({ width: 1000, height: 700 });

  await page.goto("/employees");
  await settle(page);
  const employees = page.locator(".fw-table-scroll").first();
  const e = await checkSticky(page, employees, "employees", 1);
  await shot(page, "57-employees-sticky");

  await page.goto("/attendance");
  await settle(page);
  const attendance = page.locator(".fw-table-scroll").first();
  const a = await checkSticky(page, attendance, "attendance", 0);
  await shot(page, "58-attendance-sticky");

  // The demo's lists are long enough to scroll down in a 700 px window.
  expect(e.down || a.down, "a list long enough to scroll").toBe(true);
});
