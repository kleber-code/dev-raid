import { test } from "node:test";
import assert from "node:assert/strict";
import { containment } from "../src/lib/report.js";

test("report statuses map to the launcher's classes", () => {
  assert.equal(containment("done"), "SAFE");
  assert.equal(containment("DEPLOYED"), "SAFE");
  assert.equal(containment("partial"), "EUCLID");
  assert.equal(containment("need-decision"), "KETER");
  assert.equal(containment("blocked"), "KETER");
  assert.equal(containment("working"), "");
  assert.equal(containment(undefined), "");
});
