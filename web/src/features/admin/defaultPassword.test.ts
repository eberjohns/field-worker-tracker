import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { createdOutcome, resetMessage, resetOutcome } from "./defaultPassword";

describe("default password messages", () => {
  it("say what happens after a reset", () => {
    assert.equal(resetOutcome({ username: "2901", default_password_set: true }).tone, "success");
    const none = resetOutcome({ username: "2901", default_password_set: false });
    assert.equal(none.tone, "warning");
    assert.match(none.detail, /Settings › Passwords/);
    assert.match(resetMessage("2901"), /company default password/);
  });

  it("never mention a password value", () => {
    const out = createdOutcome({ username: "3001", default_password_set: true, temporary_password: "x-y-z" });
    assert.doesNotMatch(out.detail, /x-y-z/);
  });
});
