import { test } from "node:test";
import assert from "node:assert/strict";
import { currencyForCountry } from "../format/money";
import { currencyLine } from "./currencyLine";

test("one currency is said once above the table", () => {
  const aed = currencyForCountry("AE");
  assert.deepEqual(currencyLine(["AE", "AE"]), { text: `All amounts in ${aed}`, mixed: false });
  assert.deepEqual(currencyLine([]), { text: "", mixed: false });
});

test("mixed countries name each currency and flag the rows", () => {
  const out = currencyLine(["AE", "SA", "AE"]);
  assert.equal(out.mixed, true);
  assert.match(out.text, new RegExp(`${currencyForCountry("AE")} for AE rows`));
  assert.match(out.text, new RegExp(`${currencyForCountry("SA")} for SA rows`));
});
