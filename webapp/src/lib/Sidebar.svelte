<script>
  // The left list: #main (Luna), every project's channel (leader state, workers, open tasks, unread), #deploy.
  import { S, GENERAL, DEPLOY, select, unread, setTheme, statusOf, STATUS_TEXT, openPrs, openKanban, openPhone, openHeavy, openModels } from "./store.svelte.js";
  import { heavyLine } from "./eta.js";
  import Icon from "./Icon.svelte";
  import Avatar from "./Avatar.svelte";
  import { resetText, level, windows, tokens } from "./usage.js";

  const wins = $derived(windows(S.usage));
  let setOpen = $state(false);

  const pending = $derived(S.requests.length + S.superRequests.length + S.privileges.length);
  function sub(p) {
    const bits = [STATUS_TEXT[statusOf(p)]];
    if (p.workers) bits.push(`${p.workers} worker${p.workers > 1 ? "s" : ""}`);
    if (p.open) bits.push(`${p.open} task${p.open > 1 ? "s" : ""}`);
    return bits.join(" · ");
  }
</script>

<div class="side-head">
  <span class="brand"><span class="brand-mark">dev</span> raid</span>
  <button class="icon-btn" title="Search (Ctrl+K)" aria-label="Search" onclick={() => (S.palette = true)}><Icon name="search" /></button>
</div>

<nav class="chan-list" aria-label="Channels">
  <button class="chan" class:sel={S.page === "kanban"} aria-current={S.page === "kanban" ? "page" : undefined} onclick={openKanban}>
    <span class="chan-ico"><Icon name="board" size={18} /></span>
    <span class="chan-main"><span class="chan-name">#kanban</span><span class="chan-sub">the agents' tasks</span></span>
  </button>

  <button class="chan" class:sel={S.page === "prs"} aria-current={S.page === "prs" ? "page" : undefined} onclick={openPrs}>
    <span class="chan-ico"><Icon name="pr" size={18} /></span>
    <span class="chan-main"><span class="chan-name">Pull requests</span>
      <span class="chan-sub">{S.prsState === "missing" ? "not available yet" : !S.prs ? "your inbox" : S.prs.length ? "waiting for an answer" : "nothing open"}</span></span>
    {#if S.prs?.length}<span class="pill" title="open pull requests">{S.prs.length}</span>{/if}
  </button>

  <button class="chan" class:sel={S.page === "chat" && S.channel === GENERAL} onclick={() => select(GENERAL)}>
    <span class="chan-ico"><Avatar name="luna" icon={S.luna?.icon} url={S.luna?.image_url} color="luna" featured size="lg" /></span>
    <span class="chan-main"><span class="chan-name">#main</span><span class="chan-sub">Luna · the master</span></span>
    {#if pending}<span class="pill warn" title="waiting for you">{pending}</span>{/if}
  </button>

  <div class="chan-section">Projects</div>
  {#each S.projects as p (p.project)}
    <button class="chan" class:sel={S.page === "chat" && S.channel === p.project} onclick={() => select(p.project)} title={p.project}>
      <span class="chan-ico" title="leader: {STATUS_TEXT[statusOf(p)]}">
        <Avatar name={p.alias} icon={p.face?.icon} initial={p.face?.initial} url={p.face?.image_url} color={p.face?.color} status={statusOf(p)} />
      </span>
      <span class="chan-main">
        <span class="chan-name">#{p.alias}{#if p.alias !== p.project}<span class="chan-full">{p.project}</span>{/if}</span>
        <span class="chan-sub">{sub(p)}</span>
      </span>
      {#if statusOf(p) === "attn"}<span class="pill bad" title="needs you">!</span>
      {:else if unread(p)}<span class="pill" title="new messages">new</span>{/if}
    </button>
  {:else}
    {#if S.loaded}<p class="side-empty">No projects yet.</p>{:else}<p class="side-empty">Loading…</p>{/if}
  {/each}

  <div class="chan-section">Super agents</div>
  {#each S.supers as x (x.channel)}
    <button class="chan" class:sel={S.page === "chat" && S.channel === x.channel} onclick={() => select(x.channel)} title={x.what}>
      <span class="chan-ico"><span class="dot {x.session === 'blocked' ? 'waiting' : x.session === 'running' ? 'working' : x.online ? 'idle' : 'none'}"></span></span>
      <span class="chan-main">
        <span class="chan-name">#{x.target}</span>
        <span class="chan-sub">{x.what} · {x.online ? "online" : "offline"}{x.session === "running" ? " · running" : x.session === "pending" ? " · waiting for you" : x.session === "blocked" ? " · blocked" : ""}</span>
      </span>
      {#if x.session === "pending"}<span class="pill warn">approve?</span>{/if}
    </button>
  {/each}

  <div class="chan-section">Usage</div>
  <div class="usage" aria-label="Plan usage">
    {#each wins as w (w.key)}
      <div class="u-row" title={resetText(w.reset)}>
        <span class="u-name">{w.name}</span><span class="u-pct {level(w.pct)}">{w.pct}%</span>
        <span class="u-bar"><span class="u-fill {level(w.pct)}" style="width:{Math.min(100, w.pct)}%"></span></span>
        <span class="u-reset">{resetText(w.reset) || "no reset time yet"}</span>
      </div>
    {:else}
      <p class="side-empty">{S.usage ? "No plan data yet." : "Loading…"}</p>
    {/each}
    {#if S.usage?.top?.length}
      <div class="u-top"><span class="u-name">Agents, last 24 h · {tokens(S.usage.tokens24h)}</span>
        {#each S.usage.top as t (t.project)}<span class="u-line"><span>#{t.project}</span><span>{tokens(t.tokens)}</span></span>{/each}
      </div>
    {/if}
  </div>

  <button class="chan chan-set" aria-expanded={setOpen} onclick={() => (setOpen = !setOpen)}>
    <span class="chan-ico"><Icon name="chip" size={18} /></span>
    <span class="chan-main"><span class="chan-name">Settings</span><span class="chan-sub">models · heavy jobs · phone · deploys</span></span>
    <span class="caret" class:open={setOpen}>›</span>
  </button>
  {#if setOpen}<div class="set-group">  
  <button class="chan" class:sel={S.page === "chat" && S.channel === DEPLOY} onclick={() => select(DEPLOY)}>
    <span class="chan-ico"><span class="dot deploy"></span></span>
    <span class="chan-main"><span class="chan-name">#deploy</span><span class="chan-sub">every deploy of every app</span></span>
  </button>
  <button class="chan" aria-haspopup="dialog" onclick={openModels}>
    <span class="chan-ico"><Icon name="chip" size={18} /></span>
    <span class="chan-main"><span class="chan-name">Models</span><span class="chan-sub">who uses which model</span></span>
  </button>
  <button class="chan" aria-haspopup="dialog" onclick={openHeavy}>
    <span class="chan-ico"><Icon name="bolt" size={18} /></span>
    <span class="chan-main"><span class="chan-name">Heavy jobs</span><span class="chan-sub">{heavyLine(S.heavy)}</span></span>
    {#if S.heavy?.waiting.length}<span class="pill" title="waiting in the queue">{S.heavy.waiting.length}</span>{/if}
  </button>
  <button class="chan" aria-haspopup="dialog" onclick={openPhone}>
    <span class="chan-ico"><Icon name="phone" size={18} /></span>
    <span class="chan-main"><span class="chan-name">Connect a phone</span><span class="chan-sub">pair the launcher</span></span>
  </button>

</div>{/if}
</nav>

<div class="side-foot">
  <span class="kbd-hint"><kbd>Ctrl</kbd><kbd>K</kbd> search · <kbd>Alt</kbd><kbd>↑↓</kbd> channels</span>
  <button class="icon-btn" title="Light / dark" aria-label="Toggle theme" onclick={() => setTheme(S.theme === "dark" ? "light" : "dark")}>
    <Icon name={S.theme === "dark" ? "sun" : "moon"} />
  </button>
</div>
