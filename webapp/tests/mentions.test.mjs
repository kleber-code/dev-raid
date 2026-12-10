import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { parts } from "../src/lib/mentions.js";

test("@all, @team and @crew are marked; links and other mentions stay as they were", () => {
  const got = parts("@all see https://x.dev/@team and @Crew, not @alice or me@all.com");
  assert.deepEqual(got.filter(p => p.all).map(p => p.t), ["@all", "@Crew"]);
  assert.deepEqual(got.filter(p => p.url).map(p => p.url), ["https://x.dev/@team"]);
  assert.equal(got.map(p => p.t).join(""), "@all see https://x.dev/@team and @Crew, not @alice or me@all.com");
});

test("a mirrored card carries the project tag and #main says who reads a message", () => {
  const src = f => readFileSync(new URL(`../src/lib/${f}`, import.meta.url), "utf8");
  assert.match(src("Feed.svelte"), /class="via-tag"[^>]*onclick=\{\(\) => select\(c\.via\)\}/);
  assert.match(src("Composer.svelte"), /No @ = Luna only · @name = that agent · @all = everyone/);
});
