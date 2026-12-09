<script>
  // A real terminal (xterm.js) mirroring one tmux pane over a WebSocket: the server pushes the pane's screen (colors,
  // cursor) when it changes; every key typed here goes to the pane byte for byte. Font size follows the tile width so
  // the pane's columns always fit (the agent keeps its own size: the PC layout never changes).
  import { onMount, onDestroy } from "svelte";
  import { Terminal } from "@xterm/xterm";
  import "@xterm/xterm/css/xterm.css";
  import { termUrl } from "./api.js";
  import { ui } from "./ui.svelte.js";

  let { project, pane, focused = false, maxFont = 15, onfocus = () => {} } = $props();
  let box, term, ws, ro, retry, gone = $state(false), status = $state("connecting");
  let size = { w: 80, h: 24 }, dead = false;

  const THEME = { background: "#11111b", foreground: "#cdd6f4", cursor: "#f5e0dc", selectionBackground: "#585b70",
    black: "#45475a", red: "#f38ba8", green: "#a6e3a1", yellow: "#f9e2af", blue: "#89b4fa", magenta: "#f5c2e7", cyan: "#94e2d5", white: "#bac2de",
    brightBlack: "#585b70", brightRed: "#f38ba8", brightGreen: "#a6e3a1", brightYellow: "#f9e2af", brightBlue: "#89b4fa",
    brightMagenta: "#f5c2e7", brightCyan: "#94e2d5", brightWhite: "#a6adc8" };

  function fit() {
    if (!term || !box) return;
    const cell = 0.6;                                            // monospace cell width ≈ 0.6 × font size
    const byW = Math.floor((box.clientWidth - 4) / (size.w * cell));
    const byH = Math.floor((box.clientHeight - 4) / (size.h * 1.18));
    const fs = Math.max(5, Math.min(maxFont, byW, byH > 4 ? byH : byW));
    if (term.options.fontSize !== fs) term.options.fontSize = fs;
    if (term.cols !== size.w || term.rows !== size.h) term.resize(size.w, size.h);
  }

  export function send(d) {
    if (ws && ws.readyState === 1 && d) ws.send(JSON.stringify({ t: "in", d }));
  }

  function connect() {
    if (dead) return;
    status = "connecting";
    ws = new WebSocket(termUrl(project, pane));
    ws.onopen = () => (status = "live");
    ws.onmessage = ev => {
      const m = JSON.parse(ev.data);
      if (m.t === "gone") { gone = true; return; }
      if (m.t !== "screen") return;
      if (m.w !== size.w || m.h !== size.h) { size = { w: m.w, h: m.h }; fit(); }
      const lines = m.data.replace(/\n$/, "").split("\n");
      term.write("\x1b[?25l\x1b[H" + lines.map(l => l + "\x1b[0m\x1b[K").join("\r\n") + "\x1b[0m\x1b[J" +
        `\x1b[${m.cy + 1};${m.cx + 1}H` + (m.cursor && focused ? "\x1b[?25h" : ""));
    };
    ws.onclose = () => { status = "offline"; if (!dead && !gone) retry = setTimeout(connect, 1500); };
  }

  onMount(() => {
    term = new Terminal({ fontFamily: '"JetBrains Mono", "Fira Code", ui-monospace, Menlo, monospace', fontSize: 13,
      theme: THEME, scrollback: 0, cursorBlink: false, disableStdin: false, allowTransparency: false, cols: 80, rows: 24 });
    term.open(box);
    term.onData(d => {
      if (ui.ctrl && d.length === 1) {                           // phone keys bar: Ctrl armed
        const c = d.toUpperCase().charCodeAt(0);
        if (c >= 64 && c <= 95) d = String.fromCharCode(c - 64);
        ui.ctrl = false;
      }
      send(d);
    });
    term.textarea?.addEventListener("focus", () => { ui.sendTo = send; onfocus(); });
    ro = new ResizeObserver(fit); ro.observe(box);
    connect();
  });
  onDestroy(() => { dead = true; clearTimeout(retry); ws?.close(); ro?.disconnect(); term?.dispose(); });

  $effect(() => { if (focused) { ui.sendTo = send; term?.focus(); } });
</script>

<div class="term" class:focused bind:this={box} onpointerdown={() => { onfocus(); term?.focus(); }}>
  {#if gone}<div class="overlay">This agent was closed.</div>
  {:else if status !== "live"}<div class="overlay small">{status}…</div>{/if}
</div>

<style>
  .term { position: relative; width: 100%; height: 100%; min-height: 0; background: #11111b; overflow: hidden;
    display: flex; align-items: flex-start; justify-content: center; }
  .term :global(.xterm) { padding: 2px; }
  .term :global(.xterm-viewport) { overflow: hidden !important; background: #11111b !important; }
  .overlay { position: absolute; inset: 0; display: grid; place-items: center; background: rgba(17,17,27,.82); color: #a6adc8; font-weight: 600; }
  .overlay.small { inset: auto 8px 8px auto; padding: 4px 10px; border-radius: 8px; background: #313244; font-size: 12px; }
</style>
