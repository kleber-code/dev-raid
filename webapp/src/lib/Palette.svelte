<script>
  // Ctrl+K: one fuzzy box for channels, agents (open their terminal) and actions.
  import { tick } from "svelte";
  import { S, GENERAL, DEPLOY, isProject, label, select, openTerm, chat, setTheme, openPrs, openKanban, openPhone, openEnvs, openHeavy, openModels } from "./store.svelte.js";

  let q = $state(""), sel = $state(0), input = $state();

  const items = $derived.by(() => {
    const out = [
      { kind: "channel", title: "#main", sub: "Luna, the master", run: () => select(GENERAL) },
      ...S.projects.map(p => ({ kind: "channel", title: "#" + p.alias, sub: `${p.project} · leader ${p.leader}`, run: () => select(p.project) })),
      { kind: "channel", title: "#kanban", sub: "the agents' task board", run: openKanban },
      { kind: "channel", title: "Pull requests", sub: "approve, fix or reject", run: openPrs },
      { kind: "channel", title: "#deploy", sub: "every deploy", run: () => select(DEPLOY) },
    ];
    const a = S.activity;
    if (a && isProject(S.channel)) {
      if (a.leader.pane) out.push({ kind: "agent", title: "@" + a.alias, sub: "leader terminal", run: () => openTerm(a.project, a.leader.pane, "@" + a.alias) });
      for (const w of a.workers) out.push({ kind: "agent", title: w.name, sub: w.task || "worker", run: () => openTerm(a.project, w.pane, w.name) });
      for (const t of a.terminals) out.push({ kind: "agent", title: t.name, sub: t.cmd, run: () => openTerm(a.project, t.pane, t.name) });
      const al = a.alias;
      out.push(
        { kind: "action", title: `Wake @${al}`, run: () => chat(`/wake @${al}`) },
        { kind: "action", title: `Sleep @${al}`, run: () => confirm(`Put @${al} to sleep?`) && chat(`/sleep @${al}`) },
        { kind: "action", title: `Secrets and envs of #${al}`, sub: "add or remove", run: () => openEnvs(a.project) },
        { kind: "action", title: "New task…", run: () => prefill("/task ") },
        { kind: "action", title: "New worker…", run: () => prefill("/worker ") },
        { kind: "action", title: "Think…", sub: "a deeper answer", run: () => prefill("/think ") },
      );
      if (a.app) out.push({ kind: "action", title: `Redeploy ${a.app}`, run: () => confirm(`Redeploy ${a.app}?`) && chat(`/redeploy @${al}`) },
        { kind: "action", title: `Deploy log of ${a.app}`, run: () => chat(`/log @${al}`, S.channel, `Deploy log of ${a.app}`) });
    }
    out.push(
      { kind: "action", title: "Models", sub: "who uses which model", run: openModels },
      { kind: "action", title: "Heavy jobs", sub: "what runs and who waits", run: openHeavy },
      { kind: "action", title: "Connect a phone", sub: "pair or revoke the launcher", run: openPhone },
      { kind: "action", title: S.theme === "dark" ? "Light theme" : "Dark theme", run: () => setTheme(S.theme === "dark" ? "light" : "dark") },
      { kind: "action", title: "Help: every command", run: () => chat("/help", S.channel, "Commands") },
    );
    return out;
  });

  function score(text, query) {          // subsequence match; consecutive letters and word starts score higher
    if (!query) return 1;
    const t = text.toLowerCase(); let s = 0, j = 0, run = 0;
    for (let i = 0; i < t.length && j < query.length; i++) {
      if (t[i] === query[j]) { run++; s += 1 + run * 2 + (i === 0 || /[\s#@/·-]/.test(t[i - 1]) ? 4 : 0); j++; } else run = 0;
    }
    return j === query.length ? s - t.length * 0.02 : 0;
  }
  const results = $derived.by(() => {
    const query = q.trim().toLowerCase();
    return items.map(it => ({ it, s: Math.max(score(it.title, query), score(it.sub || "", query) * 0.6) }))
      .filter(x => x.s > 0).sort((a, b) => b.s - a.s).slice(0, 12).map(x => x.it);
  });
  $effect(() => { q; sel = 0; });
  $effect(() => { if (S.palette) { q = ""; tick().then(() => input?.focus()); } });

  function prefill(t) { S.draft = t; S.focusComposer++; S.view = "chat"; }
  function run(it) { S.palette = false; it?.run(); }
  function onKey(e) {
    if (e.key === "ArrowDown") { sel = (sel + 1) % Math.max(1, results.length); e.preventDefault(); }
    else if (e.key === "ArrowUp") { sel = (sel - 1 + results.length) % Math.max(1, results.length); e.preventDefault(); }
    else if (e.key === "Enter") { run(results[sel]); e.preventDefault(); }
    else if (e.key === "Escape") { S.palette = false; e.preventDefault(); e.stopPropagation(); }
  }
</script>

{#if S.palette}
  <div class="overlay" role="presentation" onclick={e => e.target === e.currentTarget && (S.palette = false)}>
    <div class="palette" role="dialog" aria-label="Search">
      <input bind:this={input} bind:value={q} onkeydown={onKey} placeholder="Channels, agents, actions…" aria-label="Search" />
      <ul class="pal-list">
        {#each results as it, i}
          <li><button class:sel={i === sel} onmousemove={() => (sel = i)} onclick={() => run(it)}>
            <span class="pal-kind k-{it.kind}">{it.kind}</span>
            <span class="pal-title">{it.title}</span>
            {#if it.sub}<span class="pal-sub">{it.sub}</span>{/if}
          </button></li>
        {:else}
          <li class="pal-none">Nothing matches.</li>
        {/each}
      </ul>
    </div>
  </div>
{/if}
