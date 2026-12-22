import { test, expect, USERS, authFile, shot, settle, type Role } from "./fixtures";

// The main screen of each web role, with the menu that role should see (doc 10, DEC-57).
const MENU: Record<Role, { has: string[]; hasNot: string[] }> = {
  admin: {
    has: ["Dashboard", "Employees", "Payroll", "Reports", "Master Data Import", "Settings", "Audit Logs"],
    hasNot: [],
  },
  engineer: {
    has: ["Dashboard", "Approvals", "Boundaries", "Attendance", "Settings"],
    hasNot: ["Payroll", "Master Data Import", "Audit Logs"],
  },
  superintendent: {
    has: ["Dashboard", "Approvals", "Devices", "Attendance"],
    hasNot: ["Boundaries", "Payroll", "Settings", "Master Data Import"],
  },
  supervisor: {
    has: ["Dashboard", "Employees", "Attendance", "Pending Visits"],
    hasNot: ["Approvals", "Devices", "Payroll", "Settings", "Master Data Import"],
  },
};

for (const role of Object.keys(USERS) as Role[]) {
  test.describe(role, () => {
    test.use({ storageState: authFile(role) });

    test(`${role}: main screen`, async ({ page }) => {
      await page.goto("/");
      await settle(page);
      const nav = page.getByRole("navigation", { name: "Main" });
      await expect(nav).toBeVisible();
      // A link's name is its label, plus a count badge on some (Approvals).
      const item = (name: string) =>
        nav.getByRole("link", { name: new RegExp(`^${name}(\\s*\\d+)?$`) });
      for (const name of MENU[role].has) await expect(item(name)).toBeVisible();
      for (const name of MENU[role].hasNot) await expect(item(name)).toHaveCount(0);
      await expect(page.getByText(USERS[role]).first()).toBeVisible();
      await shot(page, `01-main-${role}`);
    });
  });
}
