<script>
  // The leader working, live: its Claude Code transcript (/api/live) as a chat. Its words are messages (code blocks in
  // monospace), every tool is a compact card (icon + one line) that opens to its detail and result, edits show a coloured
  // diff, errors are red, a question waits for you in red. Everything is inserted as text (no HTML from the transcript).
  import { tick } from "svelte";
  import { S, label, projectOf, statusOf, interrupt } from "./store.svelte.js";
  import Icon from "./Icon.svelte";
  import Rich from "./Rich.svelte";
  import { base } from "./api.js";
  import { slot } from "./palette.js";
  import ConfirmButton from "./ConfirmButton.svelte";

  let box = $state(), atBottom = $state(true), open = $state({}), newBelow = $state(false);

  const hm = ts => ts ? new Date(ts * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }) : "";
  const ICON = { Read: "file", Write: "edit", Edit: "edit", MultiEdit: "edit", NotebookEdit: "edit", Bash: "term", Grep: "search",
    Glob: "search", Task: "agents", Agent: "agents", WebFetch: "globe", WebSearch: "globe", TodoWrite: "list", AskUserQuestion: "ask" };
  const iconOf = t => ICON[t] || (t.startsWith("mcp__") ? "plug" : "tool");

  // rows: results folded into their tool (by ref); consecutive agent texts stacked like one sender in Discord
  const rows = $derived.by(() => {
    const res = new Map(), calls = new Set(), out = [];
    for (const e of S.live.events) if (e.kind === "tool_result") res.set(e.ref, e); else if (e.ref) calls.add(e.ref);
    let prev = null;
    for (const e of S.live.events) {
      if (e.kind === "tool_result") { if (!calls.has(e.ref)) out.push({ e, orphan: true, key: e.id }); continue; }
      const head = e.kind === "user" ? true : !(prev && prev.kind !== "user" && e.ts - prev.ts < 300);
      out.push({ e, res: res.get(e.ref), head, key: e.id });
      prev = e;
    }
    return out;
  });
  const pending = $derived(S.pending.filter(p => p.channel === S.channel));
  const p = $derived(projectOf(S.channel));
  const st = $derived(statusOf(p));
  const working = $derived(S.live.state === "working" || st === "working");

  // the pictures of a tool result, read from the transcript by the event's id
  const pics = ev => Array.from({ length: ev?.images || 0 }, (_, n) =>
    base + "api/live/image?" + new URLSearchParams({ project: S.channel, transcript: S.live.transcript || "", id: ev.id, n }));
  let shown = $state("");
  const onPic = () => { if (atBottom) toBottom(); };
  const diffClass = l => l.startsWith("+++") || l.startsWith("---") ? "dh" : l.startsWith("@@") ? "da" : l.startsWith("+") ? "dp" : l.startsWith("-") ? "dm" : "";
  const isOpen = (id, bad) => open[id] ?? !!bad;            // errors start open
  const toggle = (id, bad) => (open[id] = !isOpen(id, bad));

  function onScroll() {
    if (!box) return;
    atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
    if (atBottom) newBelow = false;
  }
  function toBottom(smooth = false) { box?.scrollTo({ top: box.scrollHeight, behavior: smooth ? "smooth" : "auto" }); newBelow = false; }
  let lastLen = 0, lastKey = "";
  $effect(() => {
    const n = S.live.events.length + pending.length, key = S.channel + "|" + S.live.transcript;
    tick().then(() => {
      if (key !== lastKey) { lastKey = key; lastLen = n; atBottom = true; toBottom(); return; }
      if (n > lastLen) { if (atBottom || pending.length) toBottom(lastLen > 0); else newBelow = true; }
      lastLen = n;
    });
  });
</script>

{#snippet pictures(ev)}
  {#if ev?.images}<div class="files lv-pics">{#each pics(ev) as src, n (src)}
    <button type="button" class="thumb" aria-label="Open image {n + 1}" onclick={() => (shown = src)}><img {src} alt="seen by the agent" loading="lazy" onload={onPic} /></button>
  {/each}</div>{/if}
{/snippet}

<svelte:window onkeydowncapture={e => { if (shown && e.key === "Escape") { shown = ""; e.preventDefault(); e.stopPropagation(); } }} />
{#if shown}
  <div class="lightbox" role="dialog" aria-modal="true" aria-label="image">
    <button type="button" class="lightbox-back" aria-label="Close" onclick={() => (shown = "")}></button>
    <img src={shown} alt="seen by the agent" />
    <div class="lightbox-bar"><button type="button" class="btn small" onclick={() => (shown = "")}>Close</button></div>
  </div>
{/if}

<div class="feed live" bind:this={box} onscroll={onScroll} role="log" aria-live="polite">
  {#if S.live.loading}
    <div class="feed-empty">Loading…</div>
  {:else if !S.live.events.length && !pending.length}
    <div class="feed-empty"><p class="feed-empty-title">@{label(S.channel)}</p>
      <p>{S.live.state === "none" ? "This leader has no conversation yet. Write below: a message wakes it and you watch it work here." : "Nothing new in this conversation yet."}</p></div>
  {:else}
    {#each rows as r (r.key)}
      {@const e = r.e}
      {#if e.kind === "user"}
        <div class="lv-user" class:interrupted={e.summary === "interrupted"}>
          {#if e.summary === "interrupted"}<span class="lv-int"><Icon name="stop" size={14} /> interrupted</span>
          {:else}<div class="card c-human mine"><div class="bubble"><div class="card-text">{e.text}</div><time class="lv-time">{hm(e.ts)}</time></div></div>{/if}
        </div>
      {:else if e.kind === "text"}
        <div class="lv-msg c-{slot(label(S.channel))}" class:head={r.head}>
          {#if r.head}<div class="lv-head"><span class="who">@{label(S.channel)}</span><time>{hm(e.ts)}</time></div>{/if}
          <div class="lv-body">
            <Rich text={e.text} />
          </div>
        </div>
      {:else if e.kind === "question"}
        <div class="lv-tool lv-question" class:answered={!!r.res}>
          <div class="lv-qhead"><Icon name="ask" size={16} /><span>{r.res ? "asked" : "asks you"}</span></div>
          <div class="lv-qtext">{e.text}</div>
          {#if e.detail}<pre class="lv-detail">{e.detail}</pre>{/if}
          {#if !r.res}<p class="lv-qhint">Answer in its terminal (Activity → @{label(S.channel)}), or write below.</p>{/if}
        </div>
      {:else if e.kind === "tool" || e.kind === "diff"}
        {@const bad = r.res && !r.res.ok}
        {@const canOpen = e.detail || r.res?.text || r.res?.detail}
        <div class="lv-tool" class:bad class:diff={e.kind === "diff"} class:running={!r.res && working}>
          <button class="lv-tool-row" onclick={() => canOpen && toggle(e.id, bad)} disabled={!canOpen} aria-expanded={isOpen(e.id, bad)}>
            <span class="lv-ico"><Icon name={iconOf(e.tool)} size={15} /></span>
            <span class="lv-sum">{e.summary}</span>
            {#if !r.res && working}<span class="lv-spin" title="running"></span>
            {:else if bad}<span class="badge bad">error</span>
            {:else if r.res?.summary}<span class="lv-meta">{r.res.summary}</span>{/if}
            {#if canOpen}<span class="lv-chev" class:open={isOpen(e.id, bad)}><Icon name="down" size={14} /></span>{/if}
          </button>
          {#if isOpen(e.id, bad)}
            {#if e.kind === "diff" && e.detail}
              <pre class="lv-diff">{#each e.detail.split("\n") as l}<span class={diffClass(l)}>{l + "\n"}</span>{/each}</pre>
            {:else if e.detail}<pre class="lv-detail">{e.detail}</pre>{/if}
            {#if r.res && (r.res.text || r.res.detail)}<pre class="lv-result" class:bad>{r.res.detail || r.res.text}</pre>{/if}
          {:else if e.kind === "diff" && e.detail}
            <pre class="lv-diff preview">{#each e.detail.split("\n").slice(2, 10) as l}<span class={diffClass(l)}>{l + "\n"}</span>{/each}</pre>
          {/if}
        </div>
        {@render pictures(r.res)}
      {:else if r.orphan}
        {@render pictures(e)}
        {#if e.text}<div class="lv-tool" class:bad={!e.ok}><pre class="lv-result" class:bad={!e.ok}>{e.text}</pre></div>{/if}
      {/if}
    {/each}
    {#each pending as m (m.id)}
      <div class="lv-user"><div class="card c-human mine pending"><div class="bubble"><div class="card-text">{m.text}</div><span class="sending">sending…</span></div></div></div>
    {/each}
  {/if}
  {#if working}
    <div class="lv-working"><span class="lv-dots"><i></i><i></i><i></i></span> @{label(S.channel)} is working…
      {#key S.channel}<ConfirmButton class="btn small bad" ask="Tap again to interrupt" title="Send Esc to the leader" onconfirm={() => interrupt()}>Interrupt</ConfirmButton>{/key}</div>
  {:else if st === "waiting"}
    <div class="lv-waiting">@{label(S.channel)} is waiting for your answer.</div>
  {/if}
</div>
{#if newBelow}<button class="new-below" onclick={() => toBottom(true)}>new activity ↓</button>{/if}
