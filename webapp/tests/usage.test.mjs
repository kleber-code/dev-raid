import test from "node:test";
import assert from "node:assert/strict";
import { resetText, level, windows, tokens } from "../src/lib/usage.js";

test("reset text: minutes, hours, days", () => {
  assert.match(resetText(1000 + 600, 1000), /^resets in 10 min/);
  assert.match(resetText(1000 + 3600 * 2 + 600, 1000), /^resets in 2 h 10 min/);
  assert.match(resetText(1000 + 86400 * 3, 1000), /^resets in 3 d/);
  assert.equal(resetText(null), "");
});
test("level and tokens", () => {
  assert.equal(level(50), "ok"); assert.equal(level(75), "warn"); assert.equal(level(92), "bad");
  assert.equal(tokens(13335568), "13.3M"); assert.equal(tokens(2500), "3k");
});
test("windows skips missing data", () => {
  assert.deepEqual(windows(null), []);
  const w = windows({ claude: { five_hour: { used_percentage: 3.2, resets_at: 5 }, seven_day: null } });
  assert.equal(w.length, 1); assert.equal(w[0].pct, 3);
});
