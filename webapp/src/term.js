// The live terminal page (shown in a frame of the app): xterm.js on a byte stream from a real tmux client of the
// agent's window (raidpoint/web.py TermStream). Output arrives as raw bytes (batched by the server, written here once
// per animation frame); every key goes straight to the server's pty with a seq number and stays queued until ACKed,
// so nothing typed is lost across a reconnect. Typed characters are painted at once by a local-echo overlay
// (xterm-zerolag-input, MIT, by the Codeman authors) and confirmed when the real echo lands.
// The page asks for the grid that fits it at a readable font. The server gives it when the agent has its own window; on
// a PC the agent keeps its size and the font scales so its grid fills the frame.
// Esc goes to the agent; Esc twice quickly closes the panel (tells the app).
import { Terminal } from "@xterm/xterm";
import "@xterm/xterm/css/xterm.css";
import { PredictiveEchoAddon } from "xterm-zerolag-input";
import { InputQueue, chunks, frameBatcher, gridFor, heartbeat, isReply, withCtrl, KEYS } from "./lib/termio.js";
import "./design/tokens.css";
import "./design/fonts.css";
import "./term.css";

const q = new URLSearchParams(location.search);
const project = q.get("project") || "", pane = q.get("pane") || "";
const base = location.pathname.replace(/[^/]*$/, "");
const url = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}${base}api/term?project=${encodeURIComponent(project)}&pane=${encodeURIComponent(pane)}`;
const box = document.getElementById("term"), statusEl = document.getElementById("status");
const keysEl = document.getElementById("keys"), ctrlBtn = document.getElementById("ctrl");

// The terminal is dark in both app themes (term.html says data-theme="dark"): agents draw for a dark screen.
const token = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const THEME = { background: token("--color-bg"), foreground: token("--color-text"), cursor: token("--color-primary"),
  cursorAccent: token("--color-bg"), selectionBackground: "#585b70",
  black: "#45475a", red: "#f38ba8", green: "#a6e3a1", yellow: "#f9e2af", blue: "#89b4fa", magenta: "#f5c2e7", cyan: "#94e2d5", white: "#bac2de",
  brightBlack: "#585b70", brightRed: "#f38ba8", brightGreen: "#a6e3a1", brightYellow: "#f9e2af", brightBlue: "#89b4fa",
  brightMagenta: "#f5c2e7", brightCyan: "#94e2d5", brightWhite: "#a6adc8" };

const FALLBACK = 'ui-monospace, "DejaVu Sans Mono", Menlo, monospace';
const term = new Terminal({ fontFamily: FALLBACK,
  fontSize: 14, theme: THEME, scrollback: 0, cursorBlink: false, allowProposedApi: false, cols: 80, rows: 24 });
term.open(box);
const echo = new PredictiveEchoAddon({ foregroundColor: THEME.foreground, backgroundColor: THEME.background });
term.loadAddon(echo);

let ws, retry, backoff = 300, size = { w: 80, h: 24 }, done = false, ctrl = false, lastEsc = 0;
const cid = "t" + Math.random().toString(36).slice(2, 12) + Date.now().toString(36);
const input = new InputQueue(cid);
const out = frameBatcher(buf => term.write(buf));
const tell = msg => parent !== window && parent.postMessage(msg, location.origin);
const setStatus = (text, cls = "") => { statusEl.textContent = text; statusEl.className = "status " + cls; statusEl.hidden = !text; };
const live = () => ws && ws.readyState === 1;
const hb = heartbeat({ ping: () => live() && ws.send('{"t":"ping"}'), onDead: () => { setStatus("no answer, reconnecting…"); ws?.close(); } });

// Font size that makes the agent's fixed grid fill the frame: measured from the rendered screen (not a guessed cell
// ratio), redone whenever the frame changes size, so the terminal grows with the window instead of staying small.
const MIN_FS = 6, MAX_FS = 32;
let fitRaf = 0, fitPass = 0;
function fit() { fitPass = 0; cancelAnimationFrame(fitRaf); fitRaf = requestAnimationFrame(doFit); }
function doFit() {
  if (term.cols !== size.w || term.rows !== size.h) term.resize(size.w, size.h);
  const scr = box.querySelector(".xterm-screen");
  const availW = box.clientWidth - 8, availH = box.clientHeight - 8, fs = term.options.fontSize;
  if (!scr || availW <= 0 || availH <= 0 || !scr.offsetWidth || !scr.offsetHeight) return;
  const cellW = scr.offsetWidth / term.cols / fs, cellH = scr.offsetHeight / term.rows / fs;   // per 1px of font
  const next = Math.max(MIN_FS, Math.min(MAX_FS, Math.floor(availW / (size.w * cellW)), Math.floor(availH / (size.h * cellH))));
  if (next !== fs) { term.options.fontSize = next; echo.refreshFont(); if (++fitPass < 3) fitRaf = requestAnimationFrame(doFit); }
}
const BASE_FS = matchMedia("(pointer: coarse)").matches ? 12 : 14;
let askTimer = 0;
function askSize() { clearTimeout(askTimer); askTimer = setTimeout(doAsk, 150); }
function doAsk() {
  const scr = box.querySelector(".xterm-screen"), fs = term.options.fontSize;
  if (!live() || !scr?.offsetWidth || !scr.offsetHeight) return;
  const g = gridFor(box.clientWidth - 8, box.clientHeight - 8, scr.offsetWidth / term.cols / fs * BASE_FS, scr.offsetHeight / term.rows / fs * BASE_FS);
  if (g) ws.send(JSON.stringify({ t: "resize", ...g }));
}
new ResizeObserver(() => { fit(); askSize(); }).observe(box);
// xterm measures its cells when the family is set: switch to Geist Mono only once the font is really there.
document.fonts?.load('14px "Geist Mono"').then(() => {
  term.options.fontFamily = token("--font-mono"); echo.refreshFont(); fit(); askSize();
}).catch(() => {});

// every key: queued with a seq (kept until the server ACKs it), sent now if the socket is up
function send(d) {
  if (!d) return;
  if (!live() && isReply(d)) return;                       // an answer for a tmux client that is gone
  for (const piece of chunks(d)) { const m = input.push(piece); if (live()) ws.send(JSON.stringify(m)); }
}

function resize(w, h) { if (w !== size.w || h !== size.h) { size = { w, h }; echo.clearPredictions(); fit(); } }

function connect() {
  if (done) return;
  clearTimeout(retry);
  setStatus("connecting…");
  ws = new WebSocket(url); ws.binaryType = "arraybuffer";
  ws.onopen = () => {
    setStatus(""); backoff = 300; hb.start();
    for (const m of input.pending) ws.send(JSON.stringify(m));          // whatever was typed while offline
  };
  ws.onmessage = ev => {
    hb.seen();
    if (typeof ev.data !== "string") { out.push(new Uint8Array(ev.data)); return; }
    const m = JSON.parse(ev.data);
    if (m.t === "ia") input.ack(m.seq);
    else if (m.t === "hello") {                                         // a fresh tmux client: it repaints everything
      out.clear(); echo.clearPredictions(); term.reset(); resize(m.w, m.h); askSize();
    }
    else if (m.t === "size") resize(m.w, m.h);
    else if (m.t === "gone") { done = true; setStatus("this terminal was closed", "big"); tell({ t: "gone" }); }
    else if (m.t === "login") { done = true; setStatus("logged out: reload the page", "big"); }
  };
  ws.onclose = () => {
    hb.stop();
    if (done) return;
    setStatus(input.size ? `offline, ${input.size} key(s) waiting, reconnecting…` : "offline, reconnecting…");
    retry = setTimeout(connect, backoff); backoff = Math.min(backoff * 2, 4000);
  };
}

function predict(d) {
  const cps = Array.from(d);
  if (cps.length === 1) {
    const cp = cps[0].codePointAt(0);
    if (cp === 0x7f) echo.predictBackspace();
    else if (cp >= 0x20) echo.predictChar(d);
    else echo.clearPredictions();                          // Enter, Ctrl+C, ...
  } else if (d.charCodeAt(0) === 0x1b) echo.clearPredictions();   // arrows, replies, bracketed paste
}

function setCtrl(on) { ctrl = on; ctrlBtn.classList.toggle("on", on); ctrlBtn.setAttribute("aria-pressed", String(on)); }
const disarmCtrl = () => setCtrl(false);

term.onData(d => {
  if (d === "\x1b") {                                      // Esc reaches the agent; a second one quickly closes
    const now = Date.now();
    if (now - lastEsc < 450) { lastEsc = 0; tell({ t: "close" }); return; }
    lastEsc = now;
  }
  if (ctrl && !isReply(d)) { d = withCtrl(d); disarmCtrl(); }   // phone key bar: Ctrl armed for one key
  if (!isReply(d)) predict(d);
  send(d);
});

// Phone key bar: Esc, Tab, one-shot Ctrl, arrows (hold to repeat), ^C, Enter. Buttons never take the focus, so the
// phone keyboard stays as it is (open or closed) while they are used.
if (matchMedia("(pointer: coarse)").matches || q.get("keys") === "1") keysEl.hidden = false;
let repeat = 0, repeatDelay = 0;
const stopRepeat = () => { clearTimeout(repeatDelay); clearInterval(repeat); };
function press(k) {
  if (k === "ctrl") { setCtrl(!ctrl); return; }
  let d = KEYS[k]; if (!d) return;
  if (ctrl && k !== "ctrl-c") { d = withCtrl(d); disarmCtrl(); }
  predict(d); send(d);
}
keysEl.addEventListener("pointerdown", e => {
  const b = e.target.closest("button"); if (!b) return;
  e.preventDefault();                                       // keep the focus (and the keyboard) where it is
  const k = b.dataset.k; press(k);
  if (b.dataset.repeat) { stopRepeat(); repeatDelay = setTimeout(() => { repeat = setInterval(() => press(k), 60); }, 400); }
});
for (const ev of ["pointerup", "pointercancel", "pointerleave"]) keysEl.addEventListener(ev, stopRepeat);
keysEl.addEventListener("click", e => e.preventDefault());
keysEl.addEventListener("contextmenu", e => e.preventDefault());   // a long press repeats, it does not open a menu

addEventListener("message", e => { if (e.origin === location.origin && e.data?.t === "focus") term.focus(); });
document.addEventListener("visibilitychange", () => { if (!document.hidden) live() ? hb.poke() : connect(); });
addEventListener("online", () => live() ? hb.poke() : connect());
connect();
term.focus();
addEventListener("pagehide", () => { done = true; clearTimeout(retry); hb.stop(); ws?.close(); });
