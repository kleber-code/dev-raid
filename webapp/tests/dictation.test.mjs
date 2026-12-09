// node --test webapp/tests  — the live-dictation cutter with a synthetic voice: 2 s "speech", 1 s pause, 1.5 s
// "speech", 2 s silence; a 30 s monologue is cut every 12 s; silence alone is never sent.
import { test } from "node:test";
import assert from "node:assert/strict";
import { segmenter, wavB64, RATE } from "../src/lib/dictation.js";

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
