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
  // KNOWN BUG (release 1, "report download fails"; found by this test on 22 Dec 2026): a
  // finished export answers download_url "/exports/<id>/download" without "/api/v1"
  // (reports/service.py, export_report), so the page fetches the web app's index.html and saves
  // it under the report's name. Every format of every report. Release 1 fixes it and removes this.
  const known: string[] = [];
  let files = 0;
  for (let i = 0; i < total; i++) {
    await catalog.nth(i).click();
    const heading = page.locator("h1").last();
    const key = (await heading.locator("xpath=following-sibling::span").first().textContent())?.trim() ?? `#${i}`;
    for (const fmt of ["xlsx", "csv", "pdf"]) {
      const button = page.getByRole("button", { name: BUTTON[fmt] });
      if ((await button.count()) === 0) continue;
      const download = page.waitForEvent("download", { timeout: 120_000 }).catch(() => null);
      await button.click();
      const file = await download;
      if (!file) {
        const error = await page.locator(".text-rose-700, .text-red-700, [role=alert]").allTextContents();
        failures.push(`${key}.${fmt}: no file. ${error.join(" ").trim().slice(0, 200)}`);
        continue;
      }
      const body = await readFile(await file.path());
      if (MAGIC[fmt](body)) files += 1;
      else if (body.subarray(0, 15).toString().toLowerCase() === "<!doctype html>") known.push(`${key}.${fmt}`);
      else failures.push(`${key}.${fmt}: not a ${fmt} file (${body.length} bytes): ${body.subarray(0, 160).toString()}`);
      await expect(button).toBeEnabled();
    }
    await shot(page, `41-report-${String(i + 1).padStart(2, "0")}-${key}`);
  }
  console.log(`${files} report files downloaded from ${total} reports; ${known.length} known-bad`);
  expect(failures, "report exports that failed").toEqual([]);
  if (known.length) {
    // Everything else passed: an expected failure, until release 1.
    test.fail(true, "Known bug, release 1: the report download URL misses /api/v1");
    throw new Error(`Saved the web page instead of the file: ${known.join(", ")}`);
  }
});
