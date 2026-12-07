import assert from "node:assert/strict";
import { test } from "node:test";

import { checkAccommodationDraft } from "./accommodationForm";

const base = { code: "ACC-9", name: "Camp Nine", address: "", latitude: "", longitude: "" };

test("code and name are needed; a location is optional", () => {
  const r = checkAccommodationDraft({ ...base, code: " ", name: "" }, "create");
  assert.ok(r.errors.code && r.errors.name);
  const ok = checkAccommodationDraft(base, "create");
  assert.deepEqual(ok.errors, {});
  assert.equal(ok.location, null);
  assert.equal(checkAccommodationDraft({ ...base, code: "" }, "edit").errors.code, undefined);
});

test("both coordinates or neither, in range", () => {
  assert.ok(checkAccommodationDraft({ ...base, latitude: "25.1" }, "create").errors.longitude);
  assert.ok(checkAccommodationDraft({ ...base, latitude: "95", longitude: "55" }, "create").errors.latitude);
  const r = checkAccommodationDraft({ ...base, latitude: "25.1", longitude: "55.2" }, "create");
  assert.deepEqual(r.location, { latitude: 25.1, longitude: 55.2 });
  assert.equal(r.warning, null);
});

test("a swapped or far-away point warns but does not block", () => {
  const swapped = checkAccommodationDraft({ ...base, latitude: "55.2", longitude: "25.1" }, "create");
  assert.deepEqual(swapped.errors, {});
  assert.match(swapped.warning ?? "", /swapped/);
  const far = checkAccommodationDraft({ ...base, latitude: "51.5", longitude: "-0.1" }, "create");
  assert.match(far.warning ?? "", /outside/);
});
