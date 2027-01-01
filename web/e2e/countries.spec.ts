import fs from "node:fs";
import { test, expect, authFile, shot, settle } from "./fixtures";

// Owner's brief for release 2: "Admin can add/edit/deactivate a country (name, code, currency
// code and symbol, time zone, weekly off). A new country copies all settings from a chosen
// existing one. The country's currency symbol is shown wherever money is shown."
test.use({ storageState: authFile("admin") });

const adminToken = (): string => {
  const state = JSON.parse(fs.readFileSync(authFile("admin"), "utf8")) as {
    origins: { localStorage: { name: string; value: string }[] }[];
  };
  const item = state.origins.flatMap((o) => o.localStorage).find((x) => x.name === "fwt_token");
  if (!item) throw new Error("no saved admin token");
  return item.value;
};

test("settings › countries: add a country, use it, set a symbol, deactivate", async ({ page }) => {
  await page.goto("/settings?tab=countries");
  await settle(page);
  const panel = page.getByTestId("countries-panel");
  await expect(panel.getByTestId("country-row-AE")).toContainText("United Arab Emirates");
  await expect(panel.getByTestId("country-row-SA")).toContainText("Asia/Riyadh");

  // Add "Test Land" (QZ, not a real ISO code), copying the UAE's settings.
  await panel.getByRole("button", { name: "Add country" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.locator("#country-name").fill("Test Land");
  await dialog.locator("#country-code").fill("qz");
  await dialog.locator("#country-time-zone").fill("Asia/Qatar");
  await dialog.locator("#country-currency-code").fill("tst");
  await dialog.locator("#country-currency-symbol").fill("T$");
  await shot(page, "71-add-country");
  await dialog.getByRole("button", { name: "Add country" }).click();
  await expect(dialog).toBeHidden();
  const row = panel.getByTestId("country-row-QZ");
  await expect(row).toContainText("Test Land");
  await expect(row).toContainText("TST");
  await expect(row).toContainText("Active");
  await shot(page, "72-countries-list");

  // The new country is offered at once, e.g. in the public holidays' country picker.
  await page.goto("/settings?tab=holidays");
  await settle(page);
  await expect(page.locator('option[value="QZ"]')).toHaveText("Test Land (QZ)");

  // A symbol for the UAE's currency labels UAE amounts (an employee's salary).
  const token = adminToken();
  const setSymbol = (symbol: string) =>
    page.evaluate(
      async ([auth, s]) => {
        const res = await fetch("/api/v1/countries/AE", {
          method: "PATCH",
          headers: { "Content-Type": "application/json", Authorization: `Bearer ${auth}` },
          body: JSON.stringify({ currency_symbol: s }),
        });
        if (!res.ok) throw new Error(`symbol not saved: ${res.status}`);
      },
      [token, symbol] as const,
    );
  try {
    await setSymbol("Dh");
    const employeeId = await page.evaluate(async (auth) => {
      const res = await fetch("/api/v1/employees?q=2701&country=AE", { headers: { Authorization: `Bearer ${auth}` } });
      const body = (await res.json()) as { id: string }[] | { items: { id: string }[] };
      const rows = Array.isArray(body) ? body : body.items;
      return rows[0]?.id ?? null;
    }, token);
    expect(employeeId, "a UAE employee in the demo data").toBeTruthy();
    await page.goto(`/employees/${employeeId}`);
    await settle(page);
    await page.getByRole("button", { name: "Salary Structure" }).click();
    await expect(page.getByText(/^Dh [\d,]+\.\d\d$/).first()).toBeVisible();
    await shot(page, "73-salary-with-symbol");
  } finally {
    await setSymbol("AED");
  }

  // Deactivate Test Land: it leaves the pickers.
  await page.goto("/settings?tab=countries");
  await settle(page);
  await panel.getByRole("button", { name: "Deactivate Test Land" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Deactivate" }).click();
  await expect(panel.getByTestId("country-row-QZ")).toContainText("Inactive");
  await expect(panel.getByRole("button", { name: "Reactivate Test Land" })).toBeVisible();
});
