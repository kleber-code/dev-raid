import test from "node:test";
import assert from "node:assert/strict";
import { age, filterColumns, findCard, keyOf, moveLocal, safeUrl, todayStart, STATUSES } from "../src/lib/kanban.js";

const card = (project, id, status) => ({ project, id, status, owner: "@x", updated: 1 });
const cols = () => STATUSES.map(([id, name]) => ({ id, name, cards: [] }));
const board = () => { const b = cols(); b[0].cards.push(card("a", "1", "todo"), card("b", "1", "todo")); return b; };

test("ages are short", () => {
  const now = 1_000_000_000;
  const at = s => age(now / 1000 - s, now);
  assert.deepEqual([at(5), at(120), at(7200), at(3 * 86400), age(0, now)], ["now", "2m", "2h", "3d", ""]);
});

test("today begins at the viewer's midnight", () => {
  const d = new Date(todayStart(new Date(2026, 11, 10, 15, 30).getTime()) * 1000);
  assert.deepEqual([d.getDate(), d.getHours(), d.getMinutes()], [10, 0, 0]);
});

test("filter by project keeps every column", () => {
  const f = filterColumns(board(), "b");
  assert.equal(f.length, 4);
  assert.deepEqual(f[0].cards.map(keyOf), ["b/1"]);
  assert.equal(filterColumns(board(), "")[0].cards.length, 2);
});

test("a move changes only that project's card", () => {
  const b = board();
  const after = moveLocal(b, "a/1", "doing", 5000);
  assert.deepEqual(after[0].cards.map(keyOf), ["b/1"]);
  assert.deepEqual([after[1].cards[0].status, after[1].cards[0].updated], ["doing", 5]);
  assert.equal(b[0].cards.length, 2);                              // the old board is not touched
  assert.equal(findCard(moveLocal(after, "a/1", "todo"), "a/1").owner, "");
  assert.equal(moveLocal(b, "a/1", "todo"), b);
  assert.equal(moveLocal(b, "a/1", "nowhere"), b);
  assert.equal(moveLocal(b, "zz/9", "done"), b);
});

test("only https links", () => {
  assert.equal(safeUrl("https://a.example/x"), "https://a.example/x");
  assert.equal(safeUrl("javascript:alert(1)"), null);
});
