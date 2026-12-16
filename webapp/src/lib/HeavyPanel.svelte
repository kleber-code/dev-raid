<script>
  // The heavy jobs of the machine (builds, full tests): what runs now, and who waits, in the order they will start.
  // The data comes with every overview poll (raidpoint/heavy.py reads it from the running processes).
  import { S, label, select, isProject } from "./store.svelte.js";
  import { span } from "./eta.js";
  import Icon from "./Icon.svelte";

  const h = $derived(S.heavy);
  const close = () => (S.heavyOpen = false);
  function go(j) { if (isProject(j.project)) { select(j.project); close(); } }
</script>

{#snippet row(j, n)}
  <li>
    <button class="heavy-job" onclick={() => go(j)} disabled={!isProject(j.project)}>
      {#if n}<span class="heavy-n">{n}</span>{:else}<span class="dot working"></span>{/if}
      <span class="phone-info"><b>{j.agent || "leader"}</b> <span>{j.project ? "#" + label(j.project) : "server"}</span>
        <small>{n ? "waiting" : "running for"} {span(j.since)} · {j.what}</small></span>
    </button>
  </li>
{/snippet}

<div class="overlay" role="presentation" onclick={e => e.target === e.currentTarget && close()}>
  <div class="sheet phone-sheet" role="dialog" aria-label="Heavy jobs">
    <header class="sheet-head"><h2>Heavy jobs</h2>
      <button class="icon-btn" aria-label="Close" onclick={close}><Icon name="x" /></button></header>
    <div class="phone-body">
      {#if h}
        <p class="phone-help">Builds and full tests. {#if h.slots > 2}Up to {h.slots} together while the server is under {h.max_use}% in use, to protect the sites.{:else}At most {h.slots} together, to protect the sites.{/if}</p>
        {#if h.cpu != null && h.mem != null}<p class="phone-help">In use now: CPU {h.cpu}%, memory {h.mem}%.</p>{/if}
        {#if h.note}<p class="phone-note" role="status">No more jobs now: {h.note}.</p>{/if}
        <h3 class="phone-title">Running ({h.running.length})</h3>
        <ul class="phone-list">{#each h.running as j (j.pid)}{@render row(j, 0)}{:else}<li class="phone-note">Nothing running.</li>{/each}</ul>
        <h3 class="phone-title">Queue ({h.waiting.length})</h3>
        <ul class="phone-list">{#each h.waiting as j, i (j.pid)}{@render row(j, i + 1)}{:else}<li class="phone-note">Nobody is waiting.</li>{/each}</ul>
      {:else}<p class="phone-note">Loading…</p>{/if}
    </div>
  </div>
</div>
