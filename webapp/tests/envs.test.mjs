import { test } from "node:test";
import assert from "node:assert/strict";
import { parseEntry } from "../src/lib/envs.js";

test("one name and its value, as typed", () => {
  assert.deepEqual(parseEntry(" API_KEY ", " a=b #c \n"), { API_KEY: "a=b #c" });
  assert.deepEqual(parseEntry("PEM", "-----\nx\n-----"), { PEM: "-----\nx\n-----" });
  assert.throws(() => parseEntry("A", "  "), /value/);
});
test(".env lines without a name", () => {
  assert.deepEqual(parseEntry("", "# c\nA=1\nexport B=\"x y\"\n\nC='#z' \nD=u=v # note"), { A: "1", B: "x y", C: "#z", D: "u=v" });
  assert.throws(() => parseEntry("", "A=1\nhunter2"), e => /Line 2/.test(e.message) && !/hunter2/.test(e.message));
  assert.throws(() => parseEntry("", ""), /name and a value/);
});
