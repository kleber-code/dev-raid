// node --test webapp/tests  — the pull request card: button states, the two taps before a deploy, chips, links.
import { test } from "node:test";
import assert from "node:assert/strict";
import { approveTap, approveLabel, buttons, canSendFix, chips, safeUrl, ordered, actionBody, ARM_MS, failedLine } from "../src/lib/prs.js";

const pr = (o = {}) => ({ project: "a", number: 1, ci: "passed", risk: "low", deploys: false, draft: false, ...o });

test("a normal PR is approved with one tap", () => {
  assert.deepEqual(approveTap(pr(), 0, 1000), { run: true, armedAt: 0 });
});

test("a PR that deploys needs a second tap: Approve and deploy", () => {
  const p = pr({ deploys: true });
  const first = approveTap(p, 0, 1000);
  assert.deepEqual(first, { run: false, armedAt: 1000 });
  assert.equal(approveLabel(p, true), "Approve and deploy");
  assert.equal(approveTap(p, 1000, 1100).run, false);              // a double click does not confirm
  assert.equal(approveTap(p, 1000, 2000).run, true);
  assert.deepEqual(approveTap(p, 1000, 1001 + ARM_MS), { run: false, armedAt: 1001 + ARM_MS });   // it disarmed
});

test("failed checks cannot be approved", () => {
  assert.equal(buttons(pr({ ci: "failed" }), false).approve, false);
});

test("button states: drafts cannot be approved, nothing while busy, Fix needs words", () => {
  assert.deepEqual(buttons(pr({ draft: true }), false), { approve: false, fix: true, reject: true });
  assert.deepEqual(buttons(pr(), true), { approve: false, fix: false, reject: false });
  assert.equal(canSendFix("  \n", false), false);
  assert.equal(canSendFix("rename it", false), true);
  assert.equal(canSendFix("rename it", true), false);
});

test("chips mark high risk and the review verdict", () => {
  const c = chips(pr({ risk: "high", ci: "failed", review: { verdict: "changes_requested", by: "luna" } }));
  assert.deepEqual(c.map(x => x.kind), ["bad", "bad", "high"]);
  assert.equal(c[1].text, "✗ Luna: changes asked");
});

test("only http links, trimmed comments, what needs you comes first", () => {
  assert.equal(safeUrl("javascript:alert(1)"), "");
  assert.equal(safeUrl("https://github.com/x"), "https://github.com/x");
  assert.equal(actionBody(pr(), "fix", " x ").comment, "x");
  const list = ordered([pr({ number: 1, luna_can_approve: true, updated: "2" }), pr({ number: 2, updated: "1" }), pr({ number: 3, draft: true, updated: "3" })]);
  assert.deepEqual(list.map(p => p.number), [2, 1, 3]);
});

test("projects that could not be read are one muted line", () => {
  assert.equal(failedLine([]), "");
  assert.equal(failedLine(["x", { project: "y" }]), "Could not read PRs of: x, y");
});
