// The live terminal page (shown in a frame of the app): xterm.js mirroring one tmux pane over a WebSocket. The server
// pushes the pane's screen (colors, cursor) when it changes; every key typed here goes to the pane byte for byte.
// The agent keeps its own size (the layout on the PC never changes): the font scales so its grid fills the frame.
// Esc goes to the agent; Esc twice quickly closes the panel (tells the app).
import { Terminal } from "@xterm/xterm";
import "@xterm/xterm/css/xterm.css";
import "./term.css";

const q = new URLSearchParams(location.search);
const project = q.get("project") || "", pane = q.get("pane") || "";
const base = location.pathname.replace(/[^/]*$/, "");
const url = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}${base}api/term?project=${encodeURIComponent(project)}&pane=${encodeURIComponent(pane)}`;
const box = document.getElementById("term"), statusEl = document.getElementById("status");
const keysEl = document.getElementById("keys"), ctrlBtn = document.getElementById("ctrl");

const THEME = { background: "#11111b", foreground: "#cdd6f4", cursor: "#f5e0dc", cursorAccent: "#11111b", selectionBackground: "#585b70",
  black: "#45475a", red: "#f38ba8", green: "#a6e3a1", yellow: "#f9e2af", blue: "#89b4fa", magenta: "#f5c2e7", cyan: "#94e2d5", white: "#bac2de",
  brightBlack: "#585b70", brightRed: "#f38ba8", brightGreen: "#a6e3a1", brightYellow: "#f9e2af", brightBlue: "#89b4fa",
  brightMagenta: "#f5c2e7", brightCyan: "#94e2d5", brightWhite: "#a6adc8" };

const term = new Terminal({ fontFamily: '"JetBrains Mono", "Fira Code", "DejaVu Sans Mono", ui-monospace, Menlo, monospace',
  fontSize: 14, theme: THEME, scrollback: 0, cursorBlink: false, allowProposedApi: false, cols: 80, rows: 24 });
term.open(box);

let ws, retry, size = { w: 80, h: 24 }, done = false, ctrl = false, lastEsc = 0;
const tell = msg => parent !== window && parent.postMessage(msg, location.origin);
const setStatus = (text, cls = "") => { statusEl.textContent = text; statusEl.className = "status " + cls; statusEl.hidden = !text; };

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
  if (next !== fs) { term.options.fontSize = next; if (++fitPass < 3) fitRaf = requestAnimationFrame(doFit); }
}
new ResizeObserver(fit).observe(box);
document.fonts?.ready.then(fit);

function send(d) { if (ws && ws.readyState === 1 && d) ws.send(JSON.stringify({ t: "in", d })); }

function connect() {
  if (done) return;
  setStatus("connecting…");
  ws = new WebSocket(url);
  ws.onopen = () => setStatus("");
  ws.onmessage = ev => {
    const m = JSON.parse(ev.data);
    if (m.t === "gone") { done = true; setStatus("this terminal was closed", "big"); tell({ t: "gone" }); return; }
    if (m.t === "login") { done = true; setStatus("logged out: reload the page", "big"); return; }
    if (m.t !== "screen") return;
    if (m.w !== size.w || m.h !== size.h) { size = { w: m.w, h: m.h }; fit(); }
    const lines = m.data.replace(/\n$/, "").split("\n");
    term.write("\x1b[?25l\x1b[H" + lines.map(l => l + "\x1b[0m\x1b[K").join("\r\n") + "\x1b[0m\x1b[J" +
      `\x1b[${m.cy + 1};${m.cx + 1}H` + (m.cursor ? "\x1b[?25h" : ""));
  };
  ws.onclose = () => { if (!done) { setStatus("offline, reconnecting…"); retry = setTimeout(connect, 1500); } };
}

term.onData(d => {
  if (d === "\x1b") {                                      // Esc reaches the agent; a second one quickly closes
    const now = Date.now();
    if (now - lastEsc < 450) { lastEsc = 0; tell({ t: "close" }); return; }
    lastEsc = now;
  }
  if (ctrl && d.length === 1) {                            // phone key bar: Ctrl armed
    const c = d.toUpperCase().charCodeAt(0);
    if (c >= 64 && c <= 95) d = String.fromCharCode(c - 64);
    ctrl = false; ctrlBtn.classList.remove("on");
  }
  send(d);
});

const KEYS = { esc: "\x1b", tab: "\t", up: "\x1b[A", down: "\x1b[B", right: "\x1b[C", left: "\x1b[D", enter: "\r", "ctrl-c": "\x03" };
if (matchMedia("(pointer: coarse)").matches) keysEl.hidden = false;
keysEl.addEventListener("click", e => {
  const k = e.target.closest("button")?.dataset.k;
  if (!k) return;
  if (k === "ctrl") { ctrl = !ctrl; ctrlBtn.classList.toggle("on", ctrl); }
  else send(KEYS[k]);
  term.focus();
});

addEventListener("message", e => { if (e.origin === location.origin && e.data?.t === "focus") term.focus(); });
new ResizeObserver(fit).observe(box);
connect();
term.focus();
addEventListener("pagehide", () => { done = true; clearTimeout(retry); ws?.close(); });
