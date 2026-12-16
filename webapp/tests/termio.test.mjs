// node --test webapp/tests  — the live terminal's wire logic: input seq/ACK queue, paste chunks, per-frame output
// batching, the ping/dead-socket watchdog, terminal replies, one-shot Ctrl.
import { test } from "node:test";
import assert from "node:assert/strict";
import { InputQueue, chunks, frameBatcher, gridFor, heartbeat, isReply, withCtrl } from "../src/lib/termio.js";

test("input stays queued until ACKed, in order, and survives a reconnect", () => {
  const q = new InputQueue("tab-1");
  const a = q.push("ls"), b = q.push("\r"), c = q.push("x");
  assert.deepEqual([a.seq, b.seq, c.seq], [1, 2, 3]);
  assert.deepEqual(a, { t: "in", d: "ls", seq: 1, cid: "tab-1" });
  assert.equal(q.ack(2), 2);                                       // an ACK covers everything up to it
  assert.deepEqual(q.pending.map(m => m.d), ["x"]);                // what a reconnect sends again
  assert.equal(q.ack(1), 0);                                       // a late, older ACK changes nothing
  q.push("y");
  assert.deepEqual(q.pending.map(m => m.seq), [3, 4]);
  q.ack(4); assert.equal(q.size, 0);
});

test("a paste is cut in pieces of at most N UTF-8 bytes, never inside a character", () => {
  const text = "ação 😀 ".repeat(500);
  const parts = chunks(text, 100);
  assert.equal(parts.join(""), text);
  for (const p of parts) assert.ok(Buffer.byteLength(p) <= 100);
  assert.deepEqual(chunks("abc"), ["abc"]);
  assert.deepEqual(chunks(""), []);
});

test("output is written once per frame, all chunks of the frame together", () => {
  const writes = [], frames = [];
  const b = frameBatcher(buf => writes.push(Array.from(buf)), cb => frames.push(cb));
  b.push(Uint8Array.of(1, 2)); b.push(Uint8Array.of(3)); b.push(new Uint8Array(0));
  assert.equal(frames.length, 1); assert.equal(writes.length, 0); assert.equal(b.size, 3);
  frames.shift()();
  assert.deepEqual(writes, [[1, 2, 3]]);
  b.push(Uint8Array.of(9)); b.clear(); frames.shift()();          // cleared on a reconnect: nothing stale is written
  assert.equal(writes.length, 1);
});

function fakeTimers() {
  let now = 0, id = 0; const due = new Map();
  return {
    setTimeout(fn, ms) { due.set(++id, { at: now + ms, fn }); return id; },
    clearTimeout(i) { due.delete(i); },
    advance(ms) {
      const end = now + ms;
      for (;;) {
        const next = [...due.entries()].filter(([, t]) => t.at <= end).sort((x, y) => x[1].at - y[1].at)[0];
        if (!next) break;
        due.delete(next[0]); now = next[1].at; next[1].fn();
      }
      now = end;
    },
  };
}

test("a ping every 30 s; 4 s of silence after it means the socket is dead", () => {
  const timers = fakeTimers(); let pings = 0, dead = 0;
  const hb = heartbeat({ ping: () => pings++, onDead: () => dead++, timers });
  hb.start();
  timers.advance(29_999); assert.equal(pings, 0);
  timers.advance(1); assert.equal(pings, 1);
  timers.advance(1000); hb.seen();                                 // the pong came back
  timers.advance(29_000); assert.equal(dead, 0); assert.equal(pings, 2);
  timers.advance(3999); assert.equal(dead, 0);
  timers.advance(1); assert.equal(dead, 1);                        // silence: reconnect
  timers.advance(120_000); assert.equal(pings, 2);                 // and it stopped itself
  hb.start(); hb.poke(); assert.equal(pings, 3);                   // the page came back: ping now
  hb.poke(); assert.equal(pings, 3);                               // one ping waits at a time
  hb.stop(); timers.advance(60_000); assert.equal(dead, 1);
});

test("terminal replies are recognized, typed keys are not", () => {
  for (const r of ["\x1b[?62;22c", "\x1b[>0;276;0c", "\x1b[12;3R", "\x1b[?2026;2$y", "\x1b]11;rgb:1111/1111/1b1b\x1b\\",
                   "\x1b]10;rgb:cdcd/d6d6/f4f4\x07", "\x1bP>|xterm.js(6.0.0)\x1b\\", "\x1b[8;24;80t"]) assert.ok(isReply(r), JSON.stringify(r));
  for (const k of ["a", "\r", "\x1b", "\x1b[A", "\x1b[1;5C", "\x7f", "hello"]) assert.ok(!isReply(k), JSON.stringify(k));
});

test("one-shot Ctrl", () => {
  assert.equal(withCtrl("c"), "\x03"); assert.equal(withCtrl("C"), "\x03"); assert.equal(withCtrl("["), "\x1b");
  assert.equal(withCtrl(" "), "\x00"); assert.equal(withCtrl("1"), "1");
  assert.equal(withCtrl("\x1b[D"), "\x1b[1;5D"); assert.equal(withCtrl("\t"), "\t");
});

test("gridFor: the characters that fit the box, inside sane limits", () => {
  assert.deepEqual(gridFor(1000, 600, 8.4, 17), { w: 119, h: 35 });
  assert.deepEqual(gridFor(200, 50, 8, 17), { w: 40, h: 10 });
  assert.equal(gridFor(0, 600, 8, 17), null);
});
