import test from "node:test";
import assert from "node:assert/strict";
import { slot, fnv1a } from "../src/lib/palette.js";

test("same slots as tests/test_palette.py", () => {
  const names = ["Kleber", "you", "@Luna", "crew", "raid", "satela", "scm", "suna-dev", "launcher", "w-web-tests", " @W-Web-Tests "];
  assert.deepEqual(names.map(slot), ["human", "human", "luna", "system", "agent-0", "agent-2", "agent-4", "agent-6", "agent-8", "agent-5", "agent-5"]);
  assert.equal(fnv1a("a"), 0xe40c292c);
});
