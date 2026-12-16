<script>
  // The live terminal panel: term.html (xterm.js over the WebSocket) in a frame, so the app keeps its strict CSP.
  // One agent at a time: the tabs switch between the leader, its workers and the other terminals of the project.
  // Esc goes to the agent; Esc twice (inside the terminal) or the close button comes back.
  import { S, closeTerm, label, openTerm } from "./store.svelte.js";
  import { termPage } from "./api.js";
  import Icon from "./Icon.svelte";

  let frame = $state();
  const t = $derived(S.term);
  const agents = $derived.by(() => {
    const a = S.activity;
    if (!t || a?.project !== t.project) return [];
    return [...(a.leader.pane ? [{ pane: a.leader.pane, name: "@" + a.alias, role: "leader", state: a.leader.state }] : []),
      ...a.workers.map(w => ({ pane: w.pane, name: w.name, role: "worker", state: w.state, task: w.task })),
      ...a.terminals.map(x => ({ pane: x.pane, name: x.name, role: "terminal", state: x.state }))];
  });
  const cur = $derived(agents.find(x => x.pane === t?.pane));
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
      <span class="dot {cur?.state || 'none'}"></span>
      <span class="term-title">{t.name}</span>
      <span class="term-sub">#{label(t.project)}{#if cur}{" · "}{cur.task || cur.role}{/if}</span>
      <span class="term-hint"><kbd>Esc</kbd><kbd>Esc</kbd> to close</span>
      <button class="icon-btn" title="Close (Esc Esc)" aria-label="Close terminal" onclick={closeTerm}><Icon name="x" /></button>
    </header>
    {#if agents.length > 1}
      <nav class="term-tabs" aria-label="Agents of this project">
        {#each agents as x (x.pane)}
          <button class="tab" class:sel={x.pane === t.pane} aria-current={x.pane === t.pane} title={x.task || x.role}
            onclick={() => openTerm(t.project, x.pane, x.name)}><span class="dot {x.state}"></span>{x.name}</button>
        {/each}
      </nav>
    {/if}
    {#key src}
      <iframe bind:this={frame} {src} title="terminal {t.name}" onload={focusFrame}></iframe>
    {/key}
  </section>
{/if}
