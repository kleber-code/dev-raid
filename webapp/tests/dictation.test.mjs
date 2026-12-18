// node --test webapp/tests  — the live-dictation cutter with a synthetic voice: 2 s "speech", 1 s pause, 1.5 s
// "speech", 2 s silence; a 30 s monologue is cut every 12 s; silence alone is never sent.
import { test } from "node:test";
import assert from "node:assert/strict";
import { segmenter, dictation, wavB64, RATE } from "../src/lib/dictation.js";

const MIC = 48000;
const tone = s => Float32Array.from({ length: Math.round(s * MIC) }, (_, i) => 0.3 * Math.sin(i / 7));
const hush = s => new Float32Array(Math.round(s * MIC));
function run(parts) {
  const pieces = []; const seg = segmenter((c, i) => pieces.push({ i, s: c.reduce((t, x) => t + x.length, 0) / RATE }));
  for (const p of parts) for (let i = 0; i < p.length; i += 4096) seg.feed(p.subarray(i, i + 4096), MIC);
  seg.end(); return { pieces, seg };
}

test("cuts at the pauses, in order", () => {
  const { pieces } = run([tone(2), hush(1), tone(1.5), hush(2)]);
  assert.equal(pieces.length, 2);
  assert.deepEqual(pieces.map(p => p.i), [0, 1]);
  assert.ok(pieces[0].s > 2 && pieces[0].s < 3.2, `first piece ${pieces[0].s}s`);
});

test("a long monologue is cut every 12 s, nothing is lost", () => {
  const { pieces, seg } = run([tone(30)]);
  assert.equal(pieces.length, 3);
  const total = seg.all().reduce((t, c) => t + c.length, 0) / RATE;
  assert.ok(Math.abs(total - 30) < 0.2);
  assert.ok(Math.abs(pieces.reduce((t, p) => t + p.s, 0) - 30) < 0.2);
});

test("silence alone is never sent", () => {
  assert.equal(run([hush(5)]).pieces.length, 0);
});

test("the WAV is 16 kHz mono 16-bit", () => {
  const b = Buffer.from(wavB64([new Float32Array(RATE)]), "base64");
  assert.equal(b.toString("ascii", 0, 4), "RIFF"); assert.equal(b.readUInt32LE(24), 16000);
  assert.equal(b.readUInt16LE(22), 1); assert.equal(b.length, 44 + RATE * 2);
});

// a dictation whose transcriptions the test answers by hand
function dictate(parts) {
  const calls = [], log = { text: [], done: [] };
  const d = dictation(() => new Promise((ok, no) => calls.push({ ok, no })), {
    onText: (heard, waiting) => log.text.push([heard, waiting]), onDone: (heard, failed) => log.done.push([heard, failed]), wait: async () => {} });
  for (const p of parts) for (let i = 0; i < p.length; i += 4096) d.feed(p.subarray(i, i + 4096), MIC);
  return { d, calls, log };
}
const tick = () => new Promise(r => setTimeout(r, 5));

test("a message waits for the last words, in spoken order, and is done once", async () => {
  const { d, calls, log } = dictate([tone(2), hush(1), tone(1.5)]);
  d.end(); d.end(); assert.equal(calls.length, 2);
  calls[1].ok("the end"); await tick();
  assert.deepEqual(log.done, []);                             // the first piece is still missing
  calls[0].ok("the start"); await tick();
  assert.deepEqual(log.done, [["the start the end", false]]);
});

test("pieces that come back while still talking do not finish it", async () => {
  const { d, calls, log } = dictate([tone(2), hush(1)]);
  calls[0].ok("hello"); await tick();
  assert.deepEqual([log.text.at(-1), log.done.length], [["hello", false], 0]);
  d.end(); assert.deepEqual(log.done, [["hello", false]]);
});

test("a short last word is kept", () => {
  const { d, calls } = dictate([tone(2), hush(1), tone(0.35)]);
  d.end(); assert.equal(calls.length, 2);
});

test("a piece that fails 3 times is reported; a cancelled dictation says nothing", async () => {
  const a = dictate([tone(2)]); a.d.end();
  for (let i = 0; i < 3; i++) { a.calls[i].no(new Error("down")); await tick(); }
  assert.deepEqual(a.log.done, [["", true]]);
  const b = dictate([tone(2)]); b.d.end(); b.d.cancel(); const n = b.log.text.length;
  b.calls[0].ok("late"); await tick();
  assert.deepEqual([b.log.done.length, b.log.text.length], [0, n]);
});
