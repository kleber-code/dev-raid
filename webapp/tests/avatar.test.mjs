import { test } from "node:test";
import assert from "node:assert/strict";
import { face } from "../src/lib/avatar.js";
import { AGENT_ICONS } from "../src/lib/agenticons.js";

test("picture, else icon, else initial", () => {
  assert.equal(face({ icon: "crown", url: "https://x/a.png" }, AGENT_ICONS).kind, "image");
  assert.equal(face({ icon: "crown", url: "https://x/a.png" }, AGENT_ICONS, "https://x/a.png").value, AGENT_ICONS.crown);
  assert.deepEqual(face({ name: "@satela" }, AGENT_ICONS), { kind: "initial", value: "S" });
  assert.equal(face({ name: "x", initial: "H" }, AGENT_ICONS).value, "H");
});

test("only names of the set are drawn", () => {
  for (const icon of ["🚀", "★", "toString", "<img src=x>"]) assert.equal(face({ name: "raid", icon }, AGENT_ICONS).kind, "initial", icon);
});

test("every icon is static svg shapes", () => {
  for (const [name, body] of Object.entries(AGENT_ICONS)) assert.match(body, /^(<(path|circle|rect|line|polyline|polygon|ellipse) [^<>]*\/>)+$/, name);
});
