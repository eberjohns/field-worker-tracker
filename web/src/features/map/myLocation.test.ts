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

test("the testing setting lets a precise place outside the countries through", () => {
  assert.deepEqual(judgeDevicePosition(76.27, 9.93, 30, true), { ok: true });
  const rough = judgeDevicePosition(76.27, 9.93, 25000, true);
  assert.equal(rough.ok, false);
  assert.match(!rough.ok ? rough.reason : "", /25 km/);
});
