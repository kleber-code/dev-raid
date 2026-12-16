// The live terminal's wire logic, kept free of the DOM so node --test can run it (webapp/tests/termio.test.mjs).
// The protocol ideas (input seq + ACK, re-send after a reconnect, output batched per frame) follow Codeman
// (MIT, https://github.com/Ark0N/Codeman); this is a small reimplementation.

// Input that must never be lost: every chunk gets a seq and stays queued until the server ACKs it ({t:"ia", seq});
// after a reconnect everything still queued is sent again (the server types a given seq only once).
export class InputQueue {
  constructor(cid) { this.cid = cid; this.seq = 0; this.items = []; }
  push(d) { const m = { t: "in", d, seq: ++this.seq, cid: this.cid }; this.items.push(m); return m; }
  ack(seq) { let n = 0; while (this.items.length && this.items[0].seq <= seq) { this.items.shift(); n++; } return n; }
  get pending() { return this.items.slice(); }
  get size() { return this.items.length; }
}

// A big paste goes out in pieces of at most `max` UTF-8 bytes, never splitting a character.
export function chunks(d, max = 4096) {
  const out = []; let cur = "", n = 0;
  for (const ch of d) {
    const b = utf8len(ch);
    if (n + b > max && cur) { out.push(cur); cur = ""; n = 0; }
    cur += ch; n += b;
  }
  if (cur) out.push(cur);
  return out;
}
const utf8len = ch => { const c = ch.codePointAt(0); return c < 0x80 ? 1 : c < 0x800 ? 2 : c < 0x10000 ? 3 : 4; };

// Output bytes are written to xterm.js once per animation frame (all chunks of that frame together).
export function frameBatcher(write, schedule = cb => requestAnimationFrame(cb)) {
  let parts = [], size = 0, queued = false;
  function flush() {
    queued = false;
    if (!parts.length) return;
    let buf;
    if (parts.length === 1) buf = parts[0];
    else { buf = new Uint8Array(size); let o = 0; for (const p of parts) { buf.set(p, o); o += p.length; } }
    parts = []; size = 0;
    write(buf);
  }
  return {
    push(u8) { if (!u8.length) return; parts.push(u8); size += u8.length; if (!queued) { queued = true; schedule(flush); } },
    flush,
    clear() { parts = []; size = 0; },
    get size() { return size; },
  };
}

// Liveness: a ping every `every` ms; no message at all within `grace` ms after a ping -> onDead (reconnect).
// poke() pings now (the page came back to the front, the network changed).
export function heartbeat({ ping, onDead, every = 30000, grace = 4000, timers = globalThis }) {
  let tick = null, dead = null;
  const clear = () => { timers.clearTimeout(tick); timers.clearTimeout(dead); tick = dead = null; };
  function arm() { timers.clearTimeout(tick); tick = timers.setTimeout(poke, every); }
  function poke() {
    arm();
    if (dead) return;                                     // a ping is already waiting for its answer
    ping();
    dead = timers.setTimeout(() => { dead = null; clear(); onDead(); }, grace);
  }
  return {
    start() { clear(); arm(); },
    seen() { timers.clearTimeout(dead); dead = null; },
    poke,
    stop: clear,
  };
}

// Answers xterm.js gives to the terminal's own queries (device attributes, cursor position, colors): only meant for
// the tmux client that asked, so they are dropped instead of queued while offline.
const REPLY = /^\x1b(P[^\x1b]*\x1b\\|\[[?>]?[\d;]*[cRnt]|\[\?[\d;]*\$y|\][\d;]*[^\x07\x1b]*(\x07|\x1b\\)|\[[IO])$/;
export const isReply = d => REPLY.test(d);

// One-shot Ctrl from the phone key bar: Ctrl+letter -> control byte, Ctrl+arrow -> xterm modifier form.
export function withCtrl(d) {
  if (d.length === 1) {
    const c = d.toUpperCase().charCodeAt(0);
    if (c >= 64 && c <= 95) return String.fromCharCode(c - 64);
    if (d === " ") return "\x00";
    return d;
  }
  const m = /^\x1b\[([ABCD])$/.exec(d);
  return m ? `\x1b[1;5${m[1]}` : d;
}

export const KEYS = { esc: "\x1b", tab: "\t", up: "\x1b[A", down: "\x1b[B", right: "\x1b[C", left: "\x1b[D", enter: "\r",
  "ctrl-c": "\x03", bs: "\x7f" };

// How many characters fit a box (pixels) with cells of cw x ch pixels; null when the box is hidden or not measured yet.
export function gridFor(width, height, cw, ch) {
  if (!(width > 0 && height > 0 && cw > 0 && ch > 0)) return null;
  return { w: Math.max(40, Math.min(240, Math.floor(width / cw))), h: Math.max(10, Math.min(100, Math.floor(height / ch))) };
}
