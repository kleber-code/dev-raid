<script>
  // The conversation as cards: your messages, leader replies, worker results, tasks, deploys, Luna's answers, and the
  // crew's system lines (dimmed). Every text is inserted as text (links are made only from http(s) URLs).
  import { tick } from "svelte";
  import { S, isProject, label, openDiff, openCompare } from "./store.svelte.js";

  let box = $state(), atBottom = $state(true), expanded = $state({}), newBelow = $state(false);
  const CLAMP = 900;
  const STACK = new Set(["msg", "reply", "think"]);   // results, tasks and deploys keep their header (the status)

  const day = ts => new Date(ts * 1000).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
  const hm = ts => new Date(ts * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  const URL_RE = /(https?:\/\/[^\s<>"')\]]+)/g;
  function parts(text) {
    return String(text).split(URL_RE).map((t, i) => (i % 2 ? { url: t, t } : { t })).filter(p => p.t);
  }
  const statusClass = s => ({ completed: "ok", done: "ok", live: "ok", allowed: "ok", failed: "bad", denied: "bad",
    interrupted: "warn", stalled: "warn", partial: "warn", unknown: "warn", building: "info", doing: "info", todo: "muted", blocked: "warn" }[s] || "muted");
  // a worker's result (to you, or the copy its leader got): its branch opens the Diff view, its variant group Compare
  function reviewOf(c) {
    if (!isProject(S.channel) || !String(c.text).startsWith("[worker ")) return null;
    const b = c.text.match(/^branch: (\S+)/m), g = c.text.match(/^group: (\S+)/m);
    return b || g ? { branch: b?.[1], group: g?.[1] } : null;
  }
  const typeLabel = { reply: "", result: "worker result", task: "task", deploy: "deploy", privilege: "privilege", think: "think" };

  // rows: day separators + cards, consecutive messages of one sender within 5 min stacked
  const rows = $derived.by(() => {
    const out = []; let lastDay = "", prev = null;
    for (const c of S.cards) {
      const d = day(c.ts);
      if (d !== lastDay) { out.push({ sep: d, key: "d" + d }); lastDay = d; prev = null; }
      const cont = prev && prev.from === c.from && prev.type === c.type && STACK.has(c.type) && c.ts - prev.ts < 300;
      out.push({ c, cont, key: c.id || c.ts }); prev = c;
    }
    return out;
  });

  const pending = $derived(S.pending.filter(p => p.channel === S.channel && !S.cards.some(c => c.from === "you" && c.text === p.text)));

  function onScroll() {
    if (!box) return;
    atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
    if (atBottom) newBelow = false;
  }
  function toBottom(smooth = false) { box?.scrollTo({ top: box.scrollHeight, behavior: smooth ? "smooth" : "auto" }); newBelow = false; }

  let lastLen = 0, lastChannel = "";
  $effect(() => {
    const n = S.cards.length + pending.length, ch = S.channel;
    tick().then(() => {
      if (ch !== lastChannel) { lastChannel = ch; lastLen = n; atBottom = true; toBottom(); return; }
      if (n > lastLen) {
        const mine = pending.length > 0 || S.cards[S.cards.length - 1]?.from === "you";
        if (atBottom || mine) toBottom(lastLen > 0); else newBelow = true;
      }
      lastLen = n;
    });
  });

  const empty = $derived(S.channel === "_general" ? "Talk to Luna, the master. She can wake any leader with @alias."
    : S.channel === "_deploy" ? "Deploys of every app show up here." : `Write to @${label(S.channel)} below: a plain message wakes the leader.`);
</script>

<div class="feed" bind:this={box} onscroll={onScroll} role="log" aria-live="polite">
  {#if S.feedLoading}
    <div class="feed-empty">Loading…</div>
  {:else if !S.cards.length && !pending.length}
    <div class="feed-empty"><p class="feed-empty-title">#{label(S.channel)}</p><p>{empty}</p>
      {#if isProject(S.channel)}<p class="hint">Try <code>/task</code>, <code>/worker</code>, <code>/think</code> or <code>/help</code>.</p>{/if}</div>
  {:else}
    {#each rows as r (r.key)}
      {#if r.sep}
        <div class="day-sep"><span>{r.sep}</span></div>
      {:else if r.c.type === "system"}
        <div class="sys-line"><span class="sys-text">{r.c.text}</span><time>{hm(r.c.ts)}</time></div>
      {:else if r.c.type === "progress"}
        <div class="sys-line progress"><span class="sys-text">{r.c.text}</span><time>{hm(r.c.ts)}</time></div>
      {:else}
        {@const c = r.c}
        {@const long = c.text.length > CLAMP && !expanded[c.id]}
        {@const rv = reviewOf(c)}
        <article class="card t-{c.type}" class:mine={c.from === "you"} class:cont={r.cont}>
          {#if !r.cont}
            <header class="card-head">
              <span class="who" class:leader={c.from.startsWith("@")} class:suna={c.from === "luna"}>{c.from}</span>
              {#if c.to && c.to !== "all" && c.to !== "you"}<span class="to">→ {c.to}</span>{/if}
              {#if typeLabel[c.type]}<span class="tag">{typeLabel[c.type]}{#if c.task} {c.task}{/if}</span>{/if}
              {#if c.status}<span class="badge {statusClass(c.status)}">{c.status}</span>{/if}
              <time>{hm(c.ts)}</time>
            </header>
          {/if}
          <div class="card-text" class:clamped={long}>{#each parts(long ? c.text.slice(0, CLAMP) + "…" : c.text) as p}{#if p.url}<a href={p.url} target="_blank" rel="noopener noreferrer">{p.t}</a>{:else}{p.t}{/if}{/each}</div>
          {#if c.text.length > CLAMP}
            <button class="link-btn" onclick={() => (expanded[c.id] = !expanded[c.id])}>{long ? "show all" : "show less"}</button>
          {/if}
          {#if rv}
            <div class="btn-row">
              {#if rv.branch}<button class="btn small" onclick={() => openDiff(S.channel, rv.branch)}>Diff</button>{/if}
              {#if rv.group}<button class="btn small" onclick={() => openCompare(S.channel, rv.group)}>Compare variants</button>{/if}
            </div>
          {/if}
        </article>
      {/if}
    {/each}
    {#each pending as p (p.id)}
      <article class="card mine pending"><div class="card-text">{p.text}</div><span class="sending">sending…</span></article>
    {/each}
  {/if}
</div>
{#if newBelow}<button class="new-below" onclick={() => toBottom(true)}>new messages ↓</button>{/if}
