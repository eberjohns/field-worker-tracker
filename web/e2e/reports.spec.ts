import { readFile } from "node:fs/promises";
import { test, expect, authFile, shot, settle } from "./fixtures";

// Every report the Admin can open, downloaded in every format it offers, with the page's
// default filters (Reports page, doc 09). Each file must arrive, be non-empty and be the
// format asked for. A failing export shows its error on the page: the test reports it by name.
test.use({ storageState: authFile("admin") });

const MAGIC: Record<string, (b: Buffer) => boolean> = {
  xlsx: (b) => b.subarray(0, 2).toString() === "PK", // a zip
  pdf: (b) => b.subarray(0, 4).toString() === "%PDF",
  csv: (b) => b.length > 0 && !b.subarray(0, 2).equals(Buffer.from("PK")) && !/^\s*</.test(b.subarray(0, 64).toString()),
};
const BUTTON: Record<string, string> = { xlsx: "Export Excel", csv: "Export CSV", pdf: "Export PDF" };

test("every report downloads in every format", async ({ page }) => {
  test.setTimeout(900_000);
  await page.goto("/reports");
  await settle(page);
  await shot(page, "40-reports");

  // The catalog: one button per report, each listing its formats.
  const catalog = page.getByRole("button").filter({ has: page.locator("p.line-clamp-2") });
  const total = await catalog.count();
  expect(total, "reports in the catalog").toBeGreaterThanOrEqual(15);

  const failures: string[] = [];
  let files = 0;
  for (let i = 0; i < total; i++) {
    await catalog.nth(i).click();
    const heading = page.locator("h1").last();
    const key = (await heading.locator("xpath=following-sibling::span").first().textContent())?.trim() ?? `#${i}`;
    for (const fmt of ["xlsx", "csv", "pdf"]) {
      const button = page.getByRole("button", { name: BUTTON[fmt] });
      if ((await button.count()) === 0) continue;
      const exported = page.waitForResponse(
        (r) => r.url().includes(`/api/v1/reports/${key}/export`) && r.request().method() === "POST",
      );
      const download = page.waitForEvent("download", { timeout: 60_000 }).catch(() => null);
      await button.click();
      const res = await exported;
      const file = await download;
      if (!file) {
        const error = await page.locator(".text-rose-700, .text-red-700, [role=alert]").allTextContents();
        failures.push(`${key}.${fmt}: export ${res.status()}, no file. ${error.join(" ").trim().slice(0, 200)}`);
        continue;
      }
      const body = await readFile(await file.path());
      if (MAGIC[fmt](body)) files += 1;
      else failures.push(`${key}.${fmt}: not a ${fmt} file (${body.length} bytes): ${body.subarray(0, 160).toString()}`);
      await expect(button).toBeEnabled();
    }
    await shot(page, `41-report-${String(i + 1).padStart(2, "0")}-${key}`);
  }
  console.log(`${files} report files downloaded from ${total} reports`);
  expect(failures, "report exports that failed").toEqual([]);
  // Every format of every report (32 files on 22 Dec 2026).
  expect(files).toBeGreaterThanOrEqual(30);
});
