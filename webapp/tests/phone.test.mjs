import test from "node:test";
import assert from "node:assert/strict";
import { countdown, when, newDevice } from "../src/lib/phone.js";

test("countdown to expiry", () => {
  assert.equal(countdown(600_000, 0), "10:00");
  assert.equal(countdown(600_000, 1), "10:00");
  assert.equal(countdown(65_000, 0), "1:05");
  assert.equal(countdown(500, 0), "0:01");
  assert.equal(countdown(0, 5000), "0:00");
});

test("device dates", () => {
  assert.equal(when(0), "never");
  assert.equal(when(undefined), "never");
  assert.match(when(1796900000, "UTC"), /^\d{1,2} [A-Z][a-z]+ 2026,? (at )?\d\d:\d\d$/);
});

test("the new phone is the one not seen before", () => {
  assert.deepEqual(newDevice([1], [{ id: 1 }, { id: 2 }]), { id: 2 });
  assert.equal(newDevice([1, 2], [{ id: 2 }]), undefined);
});
