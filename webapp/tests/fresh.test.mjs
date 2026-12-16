import { test } from "node:test";
import assert from "node:assert/strict";
import { buildOf, freshStep } from "../src/lib/fresh.js";

test("the build is the name of the app's own script", () => {
  assert.equal(buildOf("https://x/raid/index-Lj75HP7x.js?v=1"), "index-Lj75HP7x.js");
  assert.equal(buildOf("https://x/src/main.js"), "");
});
test("an old page reloads alone only when that loses nothing, and once", () => {
  const s = { mine: "a", server: "b", hidden: true, busy: false, tried: null };
  assert.equal(freshStep(s), "reload");
  assert.equal(freshStep({ ...s, hidden: false }), "ask");
  assert.equal(freshStep({ ...s, busy: true }), "ask");
  assert.equal(freshStep({ ...s, tried: "b" }), "ask");
  assert.equal(freshStep({ ...s, server: "a" }), ""); assert.equal(freshStep({ ...s, server: "" }), ""); assert.equal(freshStep({ ...s, mine: "" }), "");
});
