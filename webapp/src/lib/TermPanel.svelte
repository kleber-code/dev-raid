<script>
  // The live terminal panel: term.html (xterm.js over the WebSocket) in a frame, so the app keeps its strict CSP.
  // Esc goes to the agent; Esc twice (inside the terminal) or the close button comes back.
  import { S, closeTerm, label } from "./store.svelte.js";
  import { termPage } from "./api.js";
  import Icon from "./Icon.svelte";

  let frame = $state();
  const t = $derived(S.term);
  const src = $derived(t ? termPage(t.project, t.pane) : "");

  function onMessage(e) {
    if (e.origin !== location.origin || e.source !== frame?.contentWindow) return;
    if (e.data?.t === "close") closeTerm();
  }
  function focusFrame() { frame?.contentWindow?.postMessage({ t: "focus" }, location.origin); frame?.focus(); }
</script>

<svelte:window onmessage={onMessage} />

{#if t}
  <section class="term-panel" aria-label="Terminal {t.name}">
    <header class="term-head">
      <span class="dot working"></span>
      <span class="term-title">{t.name}</span>
      <span class="term-sub">#{label(t.project)} · {t.pane}</span>
      <span class="term-hint"><kbd>Esc</kbd><kbd>Esc</kbd> to close</span>
      <button class="icon-btn" title="Close (Esc Esc)" aria-label="Close terminal" onclick={closeTerm}><Icon name="x" /></button>
    </header>
    {#key src}
      <iframe bind:this={frame} {src} title="terminal {t.name}" onload={focusFrame}></iframe>
    {/key}
  </section>
{/if}
