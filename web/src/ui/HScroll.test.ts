import { test } from "node:test";
import assert from "node:assert/strict";
import { fadeSides, wheelDelta } from "./HScroll";

test("fadeSides fades the side(s) with more content", () => {
  assert.equal(fadeSides(0, 300, 300), "none"); // fits
  assert.equal(fadeSides(0, 300, 900), "right"); // at the start
  assert.equal(fadeSides(300, 300, 900), "both"); // in the middle
  assert.equal(fadeSides(600, 300, 900), "left"); // at the end
  assert.equal(fadeSides(599, 300, 900), "left"); // sub-pixel rounding counts as the end
});

test("a vertical wheel scrolls the strip sideways; a horizontal one wins when larger", () => {
  assert.equal(wheelDelta(0, 120), 120);
  assert.equal(wheelDelta(40, 10), 40);
  assert.equal(wheelDelta(-5, -60), -60);
});
