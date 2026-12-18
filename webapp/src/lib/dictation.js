// Live dictation, the part that does not need a browser: raw mic audio in, pieces of speech out (cut at pauses), as
// 16 kHz mono WAV in base64 for /api/transcribe. Composer.svelte feeds it; tests feed it a real recording.
export const RATE = 16000;
export const CFG = { silence: 0.7, maxPiece: 12, minPiece: 0.6, minLast: 0.2, speechRms: 0.012 };

export function downsample(buf, from) {
  if (from === RATE) return Float32Array.from(buf);
  const ratio = from / RATE, out = new Float32Array(Math.floor(buf.length / ratio));
  for (let i = 0; i < out.length; i++) {
    const a = Math.floor(i * ratio), b = Math.min(buf.length, Math.floor((i + 1) * ratio)); let sum = 0;
    for (let k = a; k < b; k++) sum += buf[k];
    out[i] = sum / Math.max(1, b - a);
  }
  return out;
}

export function wavB64(chunks) {
  const n = chunks.reduce((t, c) => t + c.length, 0);
  const buf = new ArrayBuffer(44 + n * 2), v = new DataView(buf);
  const w = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
  w(0, "RIFF"); v.setUint32(4, 36 + n * 2, true); w(8, "WAVE"); w(12, "fmt "); v.setUint32(16, 16, true);
  v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, RATE, true); v.setUint32(28, RATE * 2, true);
  v.setUint16(32, 2, true); v.setUint16(34, 16, true); w(36, "data"); v.setUint32(40, n * 2, true);
  let o = 44;
  for (const c of chunks) for (let i = 0; i < c.length; i++, o += 2) { const x = Math.max(-1, Math.min(1, c[i])); v.setInt16(o, x < 0 ? x * 0x8000 : x * 0x7fff, true); }
  let bin = ""; const bytes = new Uint8Array(buf);
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  return btoa(bin);
}

// feed(frame, sampleRate) for every mic frame; onPiece(chunks, index) gets each piece of speech; end() flushes the last
// one. all() is the whole recording (for "retry"). Pieces that are only silence are never emitted.
export function segmenter(onPiece, cfg = CFG) {
  let piece = [], len = 0, speech = false, quiet = 0, all = [], seq = 0;
  const cut = (min = cfg.minPiece) => {
    if (speech && len / RATE >= min) onPiece(piece, seq++);
    piece = []; len = 0; speech = false; quiet = 0;
  };
  return {
    feed(frame, from) {
      const pcm = downsample(frame, from);
      let sum = 0; for (let i = 0; i < pcm.length; i++) sum += pcm[i] * pcm[i];
      const rms = Math.sqrt(sum / Math.max(1, pcm.length));
      piece.push(pcm); len += pcm.length; all.push(pcm);
      if (rms > cfg.speechRms) { speech = true; quiet = 0; } else quiet += pcm.length / RATE;
      if ((speech && quiet >= cfg.silence) || len / RATE >= cfg.maxPiece) cut();
    },
    end: () => cut(cfg.minLast),                              // a short last word ("sim", "ok") still counts
    all: () => all.slice(),
    count: () => seq,
  };
}

// One dictation, from the first word to the complete text. transcribe(chunks) -> text. onText(heard, waiting) after every
// piece, in spoken order. onDone(heard, failed) exactly once, only after end() and after the last piece came back: this
// is the moment a waiting message may go out. cancel(): nothing is reported any more.
export function dictation(transcribe, { onText, onDone, wait = ms => new Promise(r => setTimeout(r, ms)) }) {
  const texts = []; let pending = 0, ended = false, over = false, failed = false;
  const heard = () => texts.filter(Boolean).join(" ").replace(/\s+/g, " ").trim();
  const check = () => { if (ended && !pending && !over) { over = true; onDone(heard(), failed); } };
  async function piece(chunks, idx) {
    pending++; texts[idx] = ""; if (!over) onText(heard(), true);
    for (let attempt = 0; attempt < 3 && !over; attempt++) {
      try { texts[idx] = ((await transcribe(chunks)) || "").trim(); break; }
      catch { if (attempt === 2) failed = true; else await wait(800 * (attempt + 1)); }
    }
    pending--;
    if (!over) onText(heard(), pending > 0);
    check();
  }
  const seg = segmenter(piece);
  return {
    feed: seg.feed, all: seg.all,
    end() { if (!ended) { seg.end(); ended = true; check(); } },
    cancel() { over = true; },
  };
}
