import { test, expect, USERS, PASSWORD, authFile, shot, type Role } from "./fixtures";

// Sign-in through the login page, once per role; the saved sessions are reused by the other
// tests. This is the "sign in" part of the plan for every web role.
for (const role of Object.keys(USERS) as Role[]) {
  test(`sign in as ${role}`, async ({ page }) => {
    await page.goto("/login");
    await page.getByPlaceholder(/ADMIN001|2701/).fill(USERS[role]);
    await page.locator('input[type="password"]').first().fill(PASSWORD);
    if (role === "admin") await shot(page, "00-login");
    await page.getByRole("button", { name: /sign in|log in/i }).click();
    await page.waitForURL((url) => !url.pathname.startsWith("/login"));
    await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
    await page.context().storageState({ path: authFile(role) });
  });
}
