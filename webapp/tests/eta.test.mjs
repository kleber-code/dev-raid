import { test } from "node:test";
import assert from "node:assert/strict";
import { etaOf, span, heavyLine } from "../src/lib/eta.js";

test("a worker's time next to the usual one", () => {
  assert.deepEqual(etaOf(1000, [420, 600], 1300), { text: "5 min so far, usually 7 to 10 min", late: false });
  assert.deepEqual(etaOf(1000, [420, 600], 1661), { text: "11 min so far, usually 7 to 10 min", late: true });
  assert.deepEqual(etaOf(1000, [61, 80], 1010), { text: "just started, usually 1 min", late: false });
  assert.deepEqual(etaOf(1000, null, 1000 + 3900), { text: "1 h 5 min so far", late: false });
  assert.equal(etaOf(null, [1, 2]).text, "");
});

test("heavy jobs line and times", () => {
  assert.equal(heavyLine({ running: [1, 2], waiting: [1] }), "2 running · 1 waiting");
  assert.equal(heavyLine({ running: [1], waiting: [] }), "1 running");
  assert.equal(heavyLine({ running: [], waiting: [] }), "nothing running");
  assert.deepEqual([span(0, 40), span(0, 300), span(0, 3900)], ["40 s", "5 min", "1 h 5 min"]);
});
