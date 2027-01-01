import assert from "node:assert/strict";
import { test } from "node:test";

import { outsideLocationsAllowed } from "./testingLocations.ts";

test("the testing setting is off unless the global value is true", () => {
  const key = "allow_outside_locations_for_testing";
  assert.equal(outsideLocationsAllowed(undefined), false);
  assert.equal(outsideLocationsAllowed([{ setting_key: key, country: null, value: false }]), false);
  assert.equal(outsideLocationsAllowed([{ setting_key: key, country: null, value: true }]), true);
  assert.equal(outsideLocationsAllowed([{ setting_key: key, country: null, value: "true" }]), true);
  assert.equal(outsideLocationsAllowed([{ setting_key: key, country: "AE", value: true }]), false);
});
