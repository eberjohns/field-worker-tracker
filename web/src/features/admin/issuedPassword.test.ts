import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { issuedPasswordFrom } from "./issuedPassword";

describe("issuedPasswordFrom", () => {
  it("reads a reset response", () => {
    assert.deepEqual(
      issuedPasswordFrom({
        message: "x",
        must_change_password: true,
        username: "2901",
        temporary_password: "Kp7m-4Xq9-Wt2z",
        expires_at: "2026-12-09T10:00:00Z",
      }),
      { username: "2901", temporary_password: "Kp7m-4Xq9-Wt2z", expires_at: "2026-12-09T10:00:00Z" },
    );
  });

  it("reads a new employee response", () => {
    const issued = issuedPasswordFrom({
      id: "e1",
      username: "3001",
      temporary_password: "Ab2c-De3f-Gh4j",
      temporary_password_expires_at: "2026-12-09T10:00:00Z",
    });
    assert.equal(issued?.username, "3001");
    assert.equal(issued?.expires_at, "2026-12-09T10:00:00Z");
  });

  it("is null when there is no password to show", () => {
    assert.equal(issuedPasswordFrom(null), null);
    assert.equal(issuedPasswordFrom({ username: "3001", temporary_password: "" }), null);
    assert.equal(issuedPasswordFrom({ message: "old server" }), null);
  });
});
