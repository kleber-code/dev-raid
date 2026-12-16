import { test } from "node:test";
import assert from "node:assert/strict";
import { blocks, spans, clipText } from "../src/lib/markup.js";

const T = "Second round:\n\n| Path | One target | Note |\n|---|---|:--:|\n| **Laser** | 8,913 | a \\| b |\n| Muralha | 7,076 |\n\nLast changes.";
test("a table between texts", () => {
  assert.deepEqual(blocks(T), [{ text: "Second round:" },
    { table: { head: ["Path", "One target", "Note"], rows: [["**Laser**", "8,913", "a | b"], ["Muralha", "7,076", ""]], align: ["left", "right", "center"] } },
    { text: "Last changes." }]);
});
test("a pipe alone is not a table", () => {
  for (const t of ["a | b\nc | d", "ls | wc\n---", "x\n|---|", "DONE|BLOCKED"]) assert.deepEqual(blocks(t), [{ text: t }], t);
});
test("code, titles and text", () => {
  assert.deepEqual(blocks("## Plan\ngo\n```js\na | b\n|--|--|\n```\nend"), [{ h: "Plan" }, { text: "go" }, { code: "a | b\n|--|--|" }, { text: "end" }]);
  assert.deepEqual(blocks("```\nopen"), [{ code: "open" }]); assert.deepEqual(blocks(""), []); assert.deepEqual(blocks(undefined), []);
  assert.deepEqual(spans("a `b` **c**"), [{ t: "a " }, { code: "b" }, { t: " " }, { b: "c" }]);
});
test("a long text is cut at a line", () => {
  assert.equal(clipText("short", 10), "short");
  assert.equal(clipText("| a | b |\n| c | d |", 12), "| a | b |\n…"); assert.equal(clipText("x".repeat(20), 10), "x".repeat(10) + "…");
});
