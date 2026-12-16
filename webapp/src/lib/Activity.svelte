<script>
  // The right side: what is happening in the open channel's project now (leader, workers and their task, other
  // terminals, open tasks, the app); in #main the whole crew, in #deploy the apps. Click an agent to open its terminal.
  import { S, GENERAL, DEPLOY, isProject, superOf, select, openTerm, openEnvs, chat, answerPrivilege } from "./store.svelte.js";
  import Icon from "./Icon.svelte";
  import Avatar from "./Avatar.svelte";
  import { chipOf } from "./supers.js";
  import ConfirmButton from "./ConfirmButton.svelte";
  import { shortTask } from "./shorttask.js";
  import { etaOf } from "./eta.js";

  const a = $derived(S.activity);
  const sup = $derived(superOf(S.channel));
  const ago = ts => {
    if (!ts) return "";
    const s = Math.max(0, Date.now() / 1000 - ts);
    return s < 60 ? "now" : s < 3600 ? `${Math.floor(s / 60)} min` : `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`;
  };
  const stClass = s => ({ todo: "muted", doing: "info", blocked: "warn" }[s] || "muted");
  const apps = $derived(S.projects.filter(p => p.app));
  const face = $derived(S.projects.find(p => p.project === a?.project)?.face);

  function redeploy(alias, app) {
    if (confirm(`Redeploy ${app} (@${alias}) now?`)) chat(`/redeploy @${alias}`, S.channel);
  }
</script>

<div class="act-scroll">
  {#if sup}
    {@const chip = chipOf(sup)}
    <section class="act-sec">
      <h3>Super agent</h3>
      <div class="agent big">
        <span class="dot {sup.session === 'running' ? 'working' : sup.session === 'blocked' ? 'waiting' : sup.online ? 'idle' : 'none'}"></span>
        <span class="agent-main">
          <span class="agent-name">@{sup.target} <span class="badge {chip.cls}">{chip.text}</span></span>
          <span class="agent-sub">{sup.what} · {sup.node ? `${sup.node} ${sup.online ? "online" : "offline"}` : "no machine connected"}</span>
        </span>
      </div>
    </section>
  {:else if isProject(S.channel)}
    {#if !a}
      <p class="act-empty">Loading…</p>
    {:else}
      <section class="act-sec">
        <h3>Leader</h3>
        <button class="agent big" disabled={!a.leader.pane} onclick={() => openTerm(a.project, a.leader.pane, "@" + a.alias)}
          title={a.leader.pane ? "open its terminal" : "asleep: a message wakes it"}>
          <Avatar name={a.alias} icon={face?.icon} initial={face?.initial} url={face?.image_url} color={face?.color} status={a.leader.state} />
          <span class="agent-main">
            <span class="agent-name">@{a.alias} <span class="state {a.leader.state}">{a.leader.state}</span></span>
            <span class="agent-sub">{a.leader.model || (a.leader.state === "asleep" ? "sleeps until a message" : "not started")}{#if a.leader.queued}{" · "}{a.leader.queued} queued{/if}</span>
          </span>
          {#if a.leader.pane}<Icon name="term" size={18} />{/if}
        </button>
        <div class="btn-row">
          {#if a.leader.pane}
            {#key a.alias}<ConfirmButton class="btn small bad" ask="Tap again to sleep" onconfirm={() => chat(`/sleep @${a.alias}`)}>Sleep</ConfirmButton>{/key}
          {:else}
            <button class="btn small" onclick={() => chat(`/wake @${a.alias}`)}>Wake</button>
          {/if}
          <button class="btn small" onclick={() => { S.draft = "/worker "; S.focusComposer++; S.view = "chat"; }}>New worker</button>
          <button class="btn small" onclick={() => { S.draft = "/task "; S.focusComposer++; S.view = "chat"; }}>New task</button>
          <button class="btn small" aria-haspopup="dialog" onclick={() => openEnvs(a.project)}>Secrets and envs</button>
        </div>
      </section>

      <section class="act-sec">
        <h3>Workers <span class="count">{a.workers.length}</span></h3>
        {#each a.workers as w (w.pane)}
          {@const eta = etaOf(w.since, w.usual)}
          <button class="agent" onclick={() => openTerm(a.project, w.pane, w.name)}>
            <span class="dot {w.state}"></span>
            <span class="agent-main">
              <span class="agent-name">{w.name} <span class="agent-meta">{w.model}</span>{#if eta.late}{" "}<span class="badge warn">late</span>{/if}</span>
              {#if eta.text}<span class="agent-sub">{eta.text}</span>{/if}
              {#if w.task}<span class="agent-task">{w.task}</span>{/if}
            </span>
            <Icon name="term" size={18} />
          </button>
        {:else}
          <p class="act-none">No workers running.</p>
        {/each}
      </section>

      {#if a.terminals.length}
        <section class="act-sec">
          <h3>Terminals <span class="count">{a.terminals.length}</span></h3>
          {#each a.terminals as t (t.pane)}
            <button class="agent" onclick={() => openTerm(a.project, t.pane, t.name)}>
              <span class="dot {t.state}"></span>
              <span class="agent-main"><span class="agent-name">{t.name}</span><span class="agent-sub">{t.cmd}</span></span>
              <Icon name="term" size={18} />
            </button>
          {/each}
        </section>
      {/if}

      <section class="act-sec">
        <h3>Open tasks <span class="count">{a.tasks.length}</span></h3>
        {#each a.tasks as t (t.id)}
          <div class="task">
            <span class="badge {stClass(t.status)}">{t.status}</span>
            <span class="task-title">{t.title}<span class="task-id">{t.id}{#if t.owner}{" · "}{t.owner}{/if}</span></span>
            <ConfirmButton class="icon-btn small" ask="Done?" title="Mark done" label="Mark task {t.id} done" onconfirm={() => chat(`/done ${t.id}`)}><Icon name="check" size={18} /></ConfirmButton>
          </div>
        {:else}
          <p class="act-none">Nothing open.</p>
        {/each}
      </section>

      {#if a.app}
        <section class="act-sec">
          <h3>App</h3>
          <div class="app-row"><Icon name="rocket" size={18} /><span class="app-name">{a.app}</span></div>
          <div class="btn-row">
            <button class="btn small bad" onclick={() => redeploy(a.alias, a.app)}>Redeploy</button>
            <button class="btn small" onclick={() => chat(`/log @${a.alias}`, S.channel, `Deploy log of ${a.app}`)}>Last deploy log</button>
          </div>
        </section>
      {/if}
    {/if}
  {:else if S.channel === GENERAL}
    {#if S.privileges.length}
      <section class="act-sec">
        <h3>PC privileges waiting</h3>
        {#each S.privileges as r (r.id)}
          <div class="priv">
            <p><b>@{r.alias}</b> wants a privileged worker.{#if r.why}{" "}Why: {r.why}{/if}</p>
            <p>Task: {shortTask(r.task)}</p>
            {#if shortTask(r.task) !== r.task}<details><summary>Full task</summary><p>{r.task}</p></details>{/if}
            <div class="btn-row"><ConfirmButton class="btn small ok" ask="Tap again to allow" onconfirm={() => answerPrivilege(r, true)}>{r.trust_hours ? `Allow (trusts it for ${r.trust_hours} h)` : "Allow"}</ConfirmButton>
              <button class="btn small bad" onclick={() => answerPrivilege(r, false)}>Deny</button></div>
          </div>
        {/each}
      </section>
    {/if}
    {#if S.trust.length}
      <section class="act-sec">
        <h3>Trusted on your PC</h3>
        {#each S.trust as t (t.project)}
          <div class="priv">
            <p><b>@{t.alias}</b> starts PC workers without asking for {t.left} more</p>
            <div class="btn-row"><button class="btn small bad" onclick={() => chat(`untrust @${t.alias}`, S.channel, `Trust in @${t.alias}`)}>End trust</button></div>
          </div>
        {/each}
      </section>
    {/if}
    <section class="act-sec">
      <h3>The crew <span class="count">{S.projects.length}</span></h3>
      {#each S.projects as p (p.project)}
        <button class="agent" onclick={() => select(p.project)}>
          <Avatar name={p.alias} icon={p.face?.icon} initial={p.face?.initial} url={p.face?.image_url} color={p.face?.color} status={p.leader} />
          <span class="agent-main">
            <span class="agent-name">@{p.alias} <span class="state {p.leader}">{p.leader}</span></span>
            <span class="agent-sub">{p.project}{#if p.workers}{" · "}{p.workers} workers{/if}{#if p.open}{" · "}{p.open} open{/if}</span>
          </span>
        </button>
      {/each}
    </section>
  {:else if S.channel === DEPLOY}
    <section class="act-sec">
      <h3>Apps <span class="count">{apps.length}</span></h3>
      {#each apps as p (p.project)}
        <div class="deploy-app">
          <div class="app-row"><Icon name="rocket" size={18} /><span class="app-name">{p.app}</span><span class="agent-meta">@{p.alias}</span></div>
          <div class="btn-row">
            <button class="btn small bad" onclick={() => redeploy(p.alias, p.app)}>Redeploy</button>
            <button class="btn small" onclick={() => chat(`/log @${p.alias}`, DEPLOY, `Deploy log of ${p.app}`)}>Log</button>
          </div>
        </div>
      {:else}
        <p class="act-none">No project is linked to a Satela app.</p>
      {/each}
    </section>
  {/if}
</div>
