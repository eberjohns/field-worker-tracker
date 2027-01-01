import fs from "node:fs";
import { test, expect, authFile, shot, settle } from "./fixtures";

// Client feedback, 22 Dec 2026: "a testing option for locations outside the UAE and Saudi
// Arabia". Owner, 3 Jan 2027: an Admin company setting, off by default. While it is on, the
// boundary editor says so; My Location works anywhere and outside boundaries get no warning.
test.use({ storageState: authFile("admin") });

const adminToken = (): string => {
  const state = JSON.parse(fs.readFileSync(authFile("admin"), "utf8")) as {
    origins: { localStorage: { name: string; value: string }[] }[];
  };
  const item = state.origins.flatMap((o) => o.localStorage).find((x) => x.name === "fwt_token");
  if (!item) throw new Error("no saved admin token");
  return item.value;
};

test("testing locations: the setting shows a Testing mode banner on the boundary editor", async ({ page }) => {
  const token = adminToken();
  await page.goto("/worksites");
  await settle(page);

  const setTesting = (on: boolean) =>
    page.evaluate(
      async ([auth, value]) => {
        const today = new Date().toISOString().slice(0, 10);
        const res = await fetch("/api/v1/settings/allow_outside_locations_for_testing", {
          method: "PUT",
          headers: { "Content-Type": "application/json", Authorization: `Bearer ${auth}` },
          body: JSON.stringify({ value, country: null, effective_from: today }),
        });
        if (!res.ok) throw new Error(`setting not saved: ${res.status} ${await res.text()}`);
      },
      [token, on] as const,
    );
  const worksiteId = await page.evaluate(async (auth) => {
    const res = await fetch("/api/v1/worksites?limit=5", { headers: { Authorization: `Bearer ${auth}` } });
    const body = (await res.json()) as { id: string }[] | { items: { id: string }[] };
    const rows = Array.isArray(body) ? body : body.items;
    return rows[0]?.id ?? null;
  }, token);
  expect(worksiteId, "a worksite in the demo data").toBeTruthy();

  // Off (the default): no banner.
  await page.goto(`/worksites/${worksiteId}?tab=boundary`);
  await settle(page);
  await expect(page.getByTestId("polygon-editor")).toBeVisible();
  await expect(page.getByTestId("testing-locations-banner")).toHaveCount(0);

  try {
    await setTesting(true);
    await page.reload();
    await settle(page);
    const banner = page.getByTestId("testing-locations-banner");
    await expect(banner).toBeVisible();
    await expect(banner).toContainText("places outside the operating countries are allowed");
    await shot(page, "74-testing-locations-banner");
  } finally {
    await setTesting(false);
  }
});
