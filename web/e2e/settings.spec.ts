import { test, expect, authFile, shot, settle } from "./fixtures";

// Client feedback, 22 Dec 2026: the Settings tabs scrolled sideways, and Passwords (the default
// password) was hard to find. Settings now has a side menu with every section in view.
test.use({ storageState: authFile("admin") });

test("settings: every section is in the side menu, and Passwords opens from it", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/settings");
  await settle(page);
  const menu = page.getByRole("navigation", { name: "Settings sections" });
  await expect(menu).toBeVisible();
  await shot(page, "54-settings-menu");

  const labels = [
    "Company Settings", "Countries", "Time Rules", "Resolver Check Tool", "Public Holidays", "Budget-Only Roles",
    "Managed Lists", "Leave Types", "Passwords", "Consent Notice", "System", "Archive & Retention",
  ];
  const viewport = page.viewportSize()!;
  for (const label of labels) {
    const item = menu.getByRole("button", { name: label, exact: true });
    await expect(item, label).toBeVisible();
    const box = await item.boundingBox();
    // In view without scrolling sideways.
    expect(box && box.x >= 0 && box.x + box.width <= viewport.width, `${label} is in view`).toBe(true);
  }
  // The page itself doesn't scroll sideways.
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);

  await menu.getByRole("button", { name: "Passwords", exact: true }).click();
  await expect(menu.getByRole("button", { name: "Passwords", exact: true })).toHaveAttribute("aria-current", "page");
  await expect(page).toHaveURL(/[?&]tab=password/);
  await expect(page.getByText(/default password/i).first()).toBeVisible();
  await shot(page, "55-settings-passwords");

  // A narrow window lists the sections above the content, in two columns or one.
  await page.setViewportSize({ width: 768, height: 900 });
  const last = menu.getByRole("button", { name: "Archive & Retention", exact: true });
  await expect(last).toBeVisible();
  const box = await last.boundingBox();
  expect(box && box.x + box.width <= 768, "the menu fits a narrow window").toBe(true);
  await shot(page, "56-settings-narrow");
});
