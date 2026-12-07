import assert from "node:assert/strict";
import { test } from "node:test";

import { checkAccommodationDraft } from "./accommodationForm";

const base = { code: "ACC-009", name: "Camp Nine", address: "" };

test("code and name are needed; the code only when creating", () => {
  const r = checkAccommodationDraft({ ...base, code: " ", name: "" }, "create");
  assert.ok(r.code && r.name);
  assert.deepEqual(checkAccommodationDraft(base, "create"), {});
  assert.equal(checkAccommodationDraft({ ...base, code: "" }, "edit").code, undefined);
});

test("the code is at most 50 characters", () => {
  assert.ok(checkAccommodationDraft({ ...base, code: "X".repeat(51) }, "create").code);
});
