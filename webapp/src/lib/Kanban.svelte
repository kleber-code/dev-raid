<script>
  // The "#kanban" page: the agents' task boards of every crew project as one board. Drag a card to another column, or
  // use the status menu on the card (keyboard and phone). A card opens its details.
  import { S, refreshKanban, moveTask, openTask, closeTask, setKanbanFilter } from "./store.svelte.js";
  import { STATUSES, age, filterColumns, keyOf, safeUrl } from "./kanban.js";
  import Icon from "./Icon.svelte";
  import Avatar from "./Avatar.svelte";

  const columns = $derived(filterColumns(S.kanban?.columns, S.kanbanFilter));
  let dragging = $state(""), over = $state("");

  const when = ts => new Date(ts * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
  const focus = el => el.focus();

  function dragStart(e, c) {
    dragging = keyOf(c);
    e.dataTransfer.setData("text/plain", dragging);
    e.dataTransfer.effectAllowed = "move";
  }
  function dragOver(e, col) {
    if (!dragging) return;                            // a file or some text from outside is not a card
    e.preventDefault(); over = col.id;
  }
  function drop(e, col) {
    if (!dragging) return;
    e.preventDefault();
    const key = dragging;
    dragEnd();
    moveTask(key, col.id);
  }
  function dragEnd() { dragging = ""; over = ""; }
</script>

<header class="top">
  <button class="icon-btn phone-only" aria-label="Projects" onclick={() => (S.view = "list")}><Icon name="back" /></button>
  <div class="top-title">
    <h1>#kanban</h1>
    <p class="top-sub">the agents' tasks · done: last 7 days</p>
  </div>
  {#if S.offline}<span class="offline" title="the server does not answer; retrying">offline</span>{/if}
  <label class="kb-filter"><span class="sr-only">Show project</span>
    <select class="kb-select" value={S.kanbanFilter} onchange={e => setKanbanFilter(e.currentTarget.value)}>
      <option value="">All projects</option>
      {#each S.kanban?.projects || [] as p (p.project)}<option value={p.project}>#{p.alias}</option>{/each}
    </select></label>
</header>

{#if S.kanbanState === "missing"}
  <div class="feed"><div class="feed-empty"><p class="feed-empty-title">Not available yet</p>
    <p>This server does not have the Kanban yet. Update dev raid on the server.</p></div></div>
{:else}
  <section class="kb-flow" aria-label="Tasks moved today">
    <span class="kb-flow-title">Moved today</span>
    {#each S.kanban?.flow || [] as f (f.project)}
      <button class="kb-flow-item c-{f.color}" aria-pressed={S.kanbanFilter === f.project}
        onclick={() => setKanbanFilter(S.kanbanFilter === f.project ? "" : f.project)}>
        <b>#{f.alias}</b> {f.moved}{#if f.done}<span class="kb-flow-done">{" · "}{f.done} done</span>{/if}
      </button>
    {:else}
      <span class="kb-flow-none">{S.kanban ? "nothing yet" : "…"}</span>
    {/each}
  </section>
  {#if S.kanbanState === "error"}<p class="pr-error" role="alert">Could not load the board: {S.kanbanError}</p>{/if}

  <div class="kb-board">
    {#each columns as col (col.id)}
      <section class="kb-col" class:over={over === col.id} aria-label="{col.name}, {col.cards.length} tasks"
        ondragover={e => dragOver(e, col)} ondragleave={e => !e.currentTarget.contains(e.relatedTarget) && (over = "")}
        ondrop={e => drop(e, col)}>
        <h2 class="kb-col-title">{col.name} <span class="kb-count">{col.cards.length}</span></h2>
        <ul class="kb-cards">
          {#each col.cards as c (keyOf(c))}
            <li class="kb-card c-{c.color}" class:dragging={dragging === keyOf(c)} draggable="true"
              ondragstart={e => dragStart(e, c)} ondragend={dragEnd}>
              <div class="kb-card-top">
                <span class="kb-tag">#{c.alias}</span>
                <span class="kb-age" title="created {when(c.created)}">{age(c.created, S.kanban.ts * 1000)}</span>
              </div>
              <button class="kb-open" onclick={() => openTask(c)}>{c.title}</button>
              <div class="kb-card-foot">
                {#if c.owner}
                  <span class="kb-owner c-{c.owner_color}"><Avatar name={c.owner} icon={c.icon} initial={c.initial} url={c.image_url} color={c.owner_color} featured={c.featured} size="sm" />{c.owner}</span>
                {:else}<span class="kb-owner kb-free">no owner</span>{/if}
                {#each c.links as l (l.url)}
                  {#if safeUrl(l.url)}<a class="kb-link" href={l.url} target="_blank" rel="noopener noreferrer">{l.label}</a>{/if}
                {/each}
              </div>
              <label class="kb-move"><span class="sr-only">Status of {c.title}</span>
                <select class="kb-select" value={c.status} onchange={e => moveTask(keyOf(c), e.currentTarget.value)}>
                  {#each STATUSES as [id, name] (id)}<option value={id}>{name}</option>{/each}
                </select></label>
            </li>
          {:else}
            <li class="kb-empty">{S.kanban ? "empty" : "Loading…"}</li>
          {/each}
        </ul>
      </section>
    {/each}
  </div>
{/if}

{#if S.task}
  {@const t = S.task}
  <div class="overlay" role="presentation" onclick={e => e.target === e.currentTarget && closeTask()}>
    <div class="sheet" role="dialog" aria-modal="true" aria-label="Task {t.id}">
      <header class="sheet-head"><h2>#{t.alias} · {t.id}</h2>
        <button class="icon-btn" aria-label="Close" use:focus onclick={closeTask}><Icon name="x" /></button></header>
      <div class="kb-detail">
        <h3 class="kb-detail-title">{t.title}</h3>
        <p class="kb-detail-meta">
          {STATUSES.find(s => s[0] === t.status)?.[1] || t.status}
          {t.owner ? ` · ${t.owner}` : ""}{t.by ? ` · asked by ${t.by}` : ""} · created {when(t.created)}
        </p>
        {#each t.links || [] as l (l.url)}
          {#if safeUrl(l.url)}<p><a href={l.url} target="_blank" rel="noopener noreferrer">{l.label}: {l.url}</a></p>{/if}
        {/each}
        {#if t.loading}<p class="kb-empty">Loading…</p>{:else if t.error}<p class="pr-error" role="alert">{t.error}</p>{:else}
          {#if t.detail}<h4>Task</h4><pre class="kb-text">{t.detail}</pre>{/if}
          {#if t.result}<h4>Result</h4><pre class="kb-text">{t.result}</pre>{/if}
          {#if t.workers?.length}
            <h4>Workers</h4>
            {#each t.workers as w (w.worker)}
              <p class="kb-detail-meta"><b>{w.worker}</b> · {w.status}{w.branch ? ` · ${w.branch}` : ""}</p>
              {#if w.summary}<pre class="kb-text">{w.summary}</pre>{/if}
            {/each}
          {/if}
          <h4>In the channels</h4>
          {#each t.lines || [] as m (m.id)}
            <p class="kb-detail-meta c-{m.color}"><b class="kb-who">{m.from}</b> → {m.to} · #{m.channel} · {when(m.ts)}</p>
            <pre class="kb-text">{m.text}</pre>
          {:else}<p class="kb-empty">No message names this task.</p>{/each}
        {/if}
      </div>
    </div>
  </div>
{/if}
