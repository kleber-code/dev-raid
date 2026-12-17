<script>
  // The conversation as cards: your messages, leader replies, worker results, tasks, deploys, Luna's answers, and the
  // crew's system lines (dimmed). How a message reads (report, worker result, reaction, folded, question) is c.display,
  // parsed by crew.parse_message. Texts are drawn by Rich.svelte (tables, code, bold, links), always as text.
  import { tick } from "svelte";
  import { S, isProject, label, projectOf, select, openDiff, openCompare, startReply } from "./store.svelte.js";
  import { recipients } from "./mentions.js";
  import { clipText } from "./markup.js";
  import Rich from "./Rich.svelte";
  import Avatar from "./Avatar.svelte";
  import Icon from "./Icon.svelte";
  import { expand, toolIcon } from "./supers.js";
  import { fileHref, mediaKind, sizeText, withNames } from "./files.js";
  import { containment } from "./report.js";

  let box = $state(), atBottom = $state(true), expanded = $state({}), newBelow = $state(false);
  let shown = $state(null), closeBtn = $state();                      // the image open full size
  $effect(() => { closeBtn?.focus(); });
  // an image grows the card when it arrives: stay at the bottom if you were there
  function onThumb() { if (atBottom) toBottom(); }
  const CLAMP = 600;
  const FIELDS = [["did", "Did"], ["next", "Next"], ["need", "Need"], ["ref", "Ref"]];
  const STACK = new Set(["msg", "reply", "think"]);   // results, tasks and deploys keep their header (the status)

  const day = ts => {
    const d = new Date(ts * 1000), ago = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(d).setHours(0, 0, 0, 0)) / 86400000);
    return ago === 0 ? "Today" : ago === 1 ? "Yesterday" : d.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
  };
  const hm = ts => new Date(ts * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  const statusClass = s => ({ completed: "ok", done: "ok", live: "ok", allowed: "ok", failed: "bad", denied: "bad",
    interrupted: "warn", stalled: "warn", partial: "warn", unknown: "warn", building: "info", doing: "info", todo: "muted", blocked: "warn", "need-decision": "warn", working: "info", idle: "muted" }[s] || "muted");
  const display = c => c.display || { kind: "text" };
  const statusOf = c => display(c).status || c.status;
  // a worker's result (to you, or the copy its leader got): its branch opens the Diff view, its variant group Compare
  function reviewOf(c) {
    if (!isProject(S.channel) || !String(c.text).startsWith("[worker ")) return null;
    const b = c.text.match(/^branch: (\S+)/m), g = c.text.match(/^group: (\S+)/m);
    return b || g ? { branch: b?.[1], group: g?.[1] } : null;
  }
  const typeLabel = { reply: "", result: "worker result", task: "task", deploy: "deploy", privilege: "privilege", think: "think" };

  // rows: day separators + cards, consecutive messages of one sender within 5 min stacked; a short reply (ACK, WILCO…)
  // is not a card: it becomes a small chip under the message before it
  const rows = $derived.by(() => {
    const out = []; let lastDay = "", prev = null, host = null;
    for (const c of expand(S.cards)) {
      if (display(c).kind === "reaction" && host) { host.reactions.push(c); continue; }
      const d = day(c.ts);
      if (d !== lastDay) { out.push({ sep: d, key: "d" + d }); lastDay = d; prev = null; }
      const cont = prev && prev.from === c.from && prev.via === c.via && prev.type === c.type && STACK.has(c.type) && display(c).kind === "text" && c.ts - prev.ts < 300;
      const row = { c, cont, key: c.id || c.ts, reactions: [] };
      out.push(row);
      if (c.type === "tools") continue;                 // the tools between two messages do not break the stacking
      prev = c;
      if (c.type !== "system" && c.type !== "progress" && display(c).kind !== "reaction") host = row;
    }
    return out;
  });

  // Reply: the hover button (desktop), a double click, a swipe right or a long press (phone). Only real messages can be answered.
  const canReply = c => !!c.id && ["msg", "reply", "result", "task", "think", "privilege", "deploy"].includes(c.type) && display(c).kind !== "reaction";
  let menuFor = $state(null), flashId = $state(null), touch = null, pressTimer = 0;
  const reply = c => { menuFor = null; startReply(c); };
  function onDbl(e, c) {
    if (!canReply(c) || e.target.closest("a, button, summary, input, textarea, img, video, audio")) return;
    window.getSelection()?.removeAllRanges(); reply(c);
  }
  function tStart(e, c) {
    if (!canReply(c) || e.touches.length !== 1) return;
    const t = e.touches[0]; touch = { x: t.clientX, y: t.clientY, c, done: false };
    clearTimeout(pressTimer); pressTimer = setTimeout(() => { if (touch) { touch.done = true; menuFor = c.id; } }, 500);
  }
  function tMove(e) {
    if (!touch) return;
    const t = e.touches[0], dx = t.clientX - touch.x, dy = t.clientY - touch.y;
    if (Math.abs(dx) > 10 || Math.abs(dy) > 10) clearTimeout(pressTimer);
    if (!touch.done && dx > 70 && Math.abs(dy) < 30) { touch.done = true; reply(touch.c); }
  }
  function tEnd() { clearTimeout(pressTimer); touch = null; }
  async function jump(id) {                                   // the quote was tapped: scroll to the original and flash it
    const el = box?.querySelector(`[data-mid="${CSS.escape(id)}"]`);
    if (!el) { return; }
    el.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    flashId = id; setTimeout(() => { if (flashId === id) flashId = null; }, 1600);
  }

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

  const empty = $derived(S.channel === "_general" ? "The team room. A plain message goes to Luna; @name wakes that agent; @all wakes everyone."
    : S.channel === "_deploy" ? "Deploys of every app show up here." : `Write to @${label(S.channel)} below: a plain message wakes the leader.`);
</script>

{#snippet linked(text)}<Rich {text} />{/snippet}

<!-- a line mirrored to #main: the project it was said in; a click opens that channel -->
{#snippet via(c)}
  {#if c.via}
    {#if projectOf(c.via)}<button type="button" class="via-tag" title={`Open #${c.via_alias}`} onclick={() => select(c.via)}>{c.via_alias}</button>
    {:else}<span class="via-tag">{c.via_alias}</span>{/if}
  {/if}
{/snippet}

<!-- the message a card answers: a small bordered block; a tap goes to the original -->
{#snippet quote(q)}
  {#if q?.excerpt}
    <button type="button" class="quote" aria-label="Go to the message you answered: {q.excerpt}" onclick={() => jump(q.id)}>
      <span class="quote-who">{q.from}</span><span class="quote-text">{q.excerpt}</span></button>
  {/if}
{/snippet}

{#snippet more(c, open)}
  <button class="link-btn" aria-expanded={open} onclick={() => (expanded[c.id] = !open)}>{open ? "show less" : "show more"}</button>
{/snippet}

{#snippet clip(text, open)}{@render linked(open ? text : clipText(text, CLAMP))}{/snippet}

{#snippet ask(text)}<div class="ask"><span class="ask-label">Question for you</span><span>{@render linked(text)}</span></div>{/snippet}

<!-- images as thumbnails (tap = full size), video and audio play in place, every other file is a chip that downloads -->
{#snippet attachments(list)}
  <div class="files">
    {#each list as a (a.line)}
      {#if a.kind === "image"}
        <button type="button" class="thumb" title={a.name} aria-label="Open image {a.name}" onclick={() => (shown = a)}>
          <img src={fileHref(a.url)} alt={a.name} onload={onThumb} /></button>
      {:else}
        {#if mediaKind(a.name) === "video"}
          <!-- svelte-ignore a11y_media_has_caption -->
          <video class="player" controls playsinline preload="metadata" src={fileHref(a.url)} aria-label={a.name} onloadedmetadata={onThumb}></video>
        {:else if mediaKind(a.name) === "audio"}
          <audio class="player" controls preload="metadata" src={fileHref(a.url)} aria-label={a.name} onloadedmetadata={onThumb}></audio>
        {/if}
        <a class="file-chip" href={fileHref(a.url)} download={a.name}>
          <span class="file-ico"><Icon name="file" /></span>
          <span class="file-info"><span class="file-name">{a.name}</span><span class="file-size">{sizeText(a.size)}</span></span>
          <span class="file-get"><Icon name="download" size={16} /></span></a>
      {/if}
    {/each}
  </div>
{/snippet}

{#snippet body(c)}
  {@const d = display(c)}
  {@const open = !!expanded[c.id]}
  {#if d.kind === "report" && d.title !== undefined}
    {#if d.title}<div class="card-title">{@render linked(d.title)}</div>{/if}
    {#if d.body}<div class="card-text">{@render clip(d.body, open)}</div>{/if}
    {#if d.ask}{@render ask(d.ask)}{/if}
    {#if d.body.length > CLAMP}{@render more(c, open)}{/if}
  {:else if d.kind === "report"}
    {#if d.body}<div class="card-text">{@render clip(d.body, open)}</div>{/if}
    <dl class="rows">
      {#each FIELDS as [key, name]}
        {#if d[key]}<div class="row row-{key}"><dt>{name}</dt><dd>{@render clip(d[key], open)}</dd></div>{/if}
      {/each}
    </dl>
    {#if [d.body, d.did, d.next, d.need, d.ref].some(v => v.length > CLAMP)}{@render more(c, open)}{/if}
  {:else if d.kind === "worker"}
    <div class="card-title">Worker {d.worker}</div>
    {#if d.summary}<div class="card-text">{@render clip(d.summary, open)}</div>{/if}
    <dl class="rows">
      {#if d.pr_url}<div class="row"><dt>PR</dt><dd>{@render linked(d.pr_url)}</dd></div>{/if}
      {#if d.branch}<div class="row"><dt>Branch</dt><dd>{d.branch}{d.uncommitted ? " (uncommitted changes!)" : ""}</dd></div>{/if}
      {#if d.next}<div class="row"><dt>Next</dt><dd>{@render clip(d.next, open)}</dd></div>{/if}
    </dl>
    {#if d.summary.length > CLAMP || d.next.length > CLAMP}{@render more(c, open)}{/if}
    {#if d.evidence || d.task}
      <details class="extra"><summary>task and checks</summary>
        <div class="card-text">{@render linked([d.task, d.evidence].filter(Boolean).join("\n"))}</div></details>
    {/if}
  {:else if d.collapsed}
    <div class="card-text">{@render linked(open ? d.text ?? c.text : d.preview)}</div>
    {#if d.ask && !open}{@render ask(d.ask)}{/if}
    {@render more(c, open)}
  {:else if d.text ?? c.text}
    <div class="card-text">{@render linked(d.text ?? c.text)}</div>
  {/if}
  {#if d.attachments}{@render attachments(d.attachments)}{/if}
{/snippet}

{#snippet chips(list, mine)}
  <div class="reactions" class:mine>
    {#each list as x (x.id)}
      <span class="chip c-{x.color || 'system'}" title={`${x.from} · ${hm(x.ts)}`}><b>{x.display.word === "HEARTBEAT_OK" ? "no news" : x.display.word}</b>
        <span class="chip-who">{x.from}</span>{@render via(x)}{#if x.display.text}<span class="chip-text">{x.display.text}</span>{/if}</span>
    {/each}
  </div>
{/snippet}

<!-- the tools a super agent ran: the same compact rows as the leader's Live view; a long run folds to its last three -->
{#snippet tools(c)}
  {@const open = !!expanded[c.id]}
  <div class="lv-tool tool-group">
    {#if c.tools.length > 3}
      <button class="link-btn" aria-expanded={open} onclick={() => (expanded[c.id] = !open)}>{open ? "show less" : `${c.tools.length - 3} earlier steps`}</button>
    {/if}
    {#each open ? c.tools : c.tools.slice(-3) as t}
      <div class="lv-tool-row" title={t}><span class="lv-ico"><Icon name={toolIcon(t)} size={15} /></span><span class="lv-sum">{t}</span></div>
    {/each}
  </div>
{/snippet}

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
        <div class="sys-line">
          <span class="sys-text">{#if r.c.from}<span class="sys-who">{r.c.from}</span>{" · "}{/if}{r.c.display?.collapsed && !expanded[r.c.id] ? r.c.display.preview : r.c.text}
            {#if r.c.display?.collapsed}{@render more(r.c, !!expanded[r.c.id])}{/if}</span><time>{hm(r.c.ts)}</time></div>
        {#if r.reactions.length}{@render chips(r.reactions)}{/if}
      {:else if r.c.type === "tools"}
        {@render tools(r.c)}
      {:else if r.c.type === "progress"}
        <div class="sys-line progress"><span class="sys-text">{r.c.text}</span><time>{hm(r.c.ts)}</time></div>
      {:else if r.c.display?.kind === "reaction"}
        {@render chips([r.c])}
      {:else}
        {@const c = r.c}
        {@const rv = reviewOf(c)}
        {@const mine = c.from === "you"}
        {@const rc = recipients(c.to, mine)}
        <article class="card c-{c.color || 'system'} t-{c.type} k-{display(c).kind}" class:question={display(c).highlight === "question"} class:mine class:cont={r.cont} class:flash={flashId === c.id} data-mid={c.id} title={mine ? hm(c.ts) : undefined}
          ondblclick={e => onDbl(e, c)} ontouchstart={e => tStart(e, c)} ontouchmove={tMove} ontouchend={tEnd} ontouchcancel={tEnd}>
          {#if mine}<span class="sr-only">you, {hm(c.ts)}</span>{/if}
          {#if !r.cont && (!mine || rc.length || c.via || typeLabel[c.type] || statusOf(c))}
            <header class="card-head">
              {#if !mine}
                <Avatar name={c.from} icon={c.icon} initial={c.initial} url={c.image_url} color={c.color || "system"} featured={c.featured} />
                <span class="who">{c.from}</span>
              {/if}
              {@render via(c)}
              {#if rc.length}<span class="rcpt" aria-label="to {rc.join(', ')}">{#each rc as x}<span class="rcpt-chip">{x}</span>{/each}</span>{/if}
              {#if typeLabel[c.type]}<span class="tag">{typeLabel[c.type]}{#if c.task} {c.task}{/if}</span>{/if}
              {#if containment(statusOf(c))}{@const k = containment(statusOf(c))}<span class="badge status chip-class {k.toLowerCase()}">{statusOf(c)} · {k}</span>
              {:else if statusOf(c)}<span class="badge status {statusClass(statusOf(c))}">{statusOf(c)}</span>{/if}
              {#if !mine}<time>{hm(c.ts)}</time>{/if}
            </header>
          {:else if rc.length}
            <span class="rcpt" aria-label="to {rc.join(', ')}">{#each rc as x}<span class="rcpt-chip">{x}</span>{/each}</span>
          {/if}
          <div class="bubble">
            {@render quote(c.reply_to)}
            {@render body(c)}
            {#if rv}
              <div class="btn-row">
                {#if rv.branch}<button class="btn small" onclick={() => openDiff(S.channel, rv.branch)}>Diff</button>{/if}
                {#if rv.group}<button class="btn small" onclick={() => openCompare(S.channel, rv.group)}>Compare variants</button>{/if}
              </div>
            {/if}
          </div>
          {#if canReply(c)}
            <button type="button" class="reply-btn" aria-label="Reply to this message" title="Reply" onclick={() => reply(c)}><Icon name="reply" size={15} /></button>
            {#if menuFor === c.id}
              <div class="reply-menu" role="menu"><button type="button" role="menuitem" onclick={() => reply(c)}><Icon name="reply" size={16} /> Reply</button>
                <button type="button" role="menuitem" onclick={() => (menuFor = null)}>Cancel</button></div>
            {/if}
          {/if}
        </article>
        {#if r.reactions.length}{@render chips(r.reactions, mine)}{/if}
      {/if}
    {/each}
    {#each pending as p (p.id)}
      <article class="card c-human mine pending"><div class="bubble">{@render quote(p.reply)}<div class="card-text">{@render linked(withNames(p.text))}</div><span class="sending">sending…</span></div></article>
    {/each}
  {/if}
</div>
{#if newBelow}<button class="new-below" onclick={() => toBottom(true)}>new messages ↓</button>{/if}

<svelte:window onkeydowncapture={e => { if (shown && e.key === "Escape") { shown = null; e.preventDefault(); e.stopPropagation(); } }} />
{#if shown}
  <div class="lightbox" role="dialog" aria-modal="true" aria-label={shown.name}>
    <button type="button" class="lightbox-back" aria-label="Close" onclick={() => (shown = null)}></button>
    <img src={fileHref(shown.url)} alt={shown.name} />
    <div class="lightbox-bar"><span class="file-name">{shown.name}</span>
      <a class="btn small" href={fileHref(shown.url)} download={shown.name}>Download</a>
      <button type="button" class="btn small" bind:this={closeBtn} onclick={() => (shown = null)}>Close</button></div>
  </div>
{/if}
