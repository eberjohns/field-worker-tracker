import assert from "node:assert/strict";
import { test } from "node:test";

import { judgeDevicePosition } from "./myLocation";

test("a precise position in the UAE moves the map", () => {
  assert.deepEqual(judgeDevicePosition(55.27, 25.2, 30), { ok: true });
});

test("an internet guess in London is refused with a reason", () => {
  const r = judgeDevicePosition(-0.12, 51.5, 25000);
  assert.equal(r.ok, false);
  assert.match(!r.ok ? r.reason : "", /outside/);
});

test("a rough position inside the country is refused too", () => {
  const r = judgeDevicePosition(55.27, 25.2, 15000);
  assert.equal(r.ok, false);
  assert.match(!r.ok ? r.reason : "", /15 km/);
});
