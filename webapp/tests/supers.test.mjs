import test from "node:test";
import assert from "node:assert/strict";
import { expand, toolIcon, chipOf, timeLeft } from "../src/lib/supers.js";

const progress = (id, parts) => ({ id, ts: 1, from: "@root", type: "progress", text: "x", parts });

test("progress cards become replies, one tool group across batches, and system notes", () => {
  const got = expand([
    progress("a", [{ text: "checking", display: { kind: "text" } }, { tools: ["$ df -h"] }]),
    progress("b", [{ tools: ["Read /etc/fstab"] }, { note: "still working (5 min)" }]),
    { id: "c", type: "msg", from: "you", text: "ok" },
  ]);
  assert.deepEqual(got.map(c => c.type), ["reply", "tools", "system", "msg"]);
  assert.deepEqual(got[1].tools, ["$ df -h", "Read /etc/fstab"]);
  assert.equal(got[1].id, "a:1");                       // a stable key while the group grows
  assert.equal(new Set(got.map(c => c.id)).size, 4);
});

test("expand does not change the cards it was given", () => {
  const cards = [progress("a", [{ tools: ["$ a"] }]), progress("b", [{ tools: ["$ b"] }])];
  expand(cards); expand(cards);
  assert.deepEqual(cards[0].parts[0].tools, ["$ a"]);
});

test("tool icons and the status chip", () => {
  assert.deepEqual(["$ ls", "Read x", "mcp__a__b {}", "ToolSearch {}"].map(toolIcon), ["term", "file", "plug", "tool"]);
  assert.equal(timeLeft(3700, 0), "1 h 2 min left");
  assert.equal(timeLeft(3600, 0), "1 h left");
  assert.equal(chipOf({ session: "running", online: true, until: 600 }, 0).text, "running · 10 min left");
  assert.equal(chipOf({ session: "blocked", online: true }).cls, "warn");
  assert.equal(chipOf({ session: "", online: false }).text, "offline");
  assert.equal(chipOf({ session: "", online: true }).text, "idle");
});
