<script>
  // /dev/raid web app: projects on the left, the open channel's conversation in the middle (message box always at the
  // bottom), what is happening on the right; live terminals open over it. On a phone: projects → chat → activity.
  import { onMount } from "svelte";
  import { S, GENERAL, isProject, superOf, label, projectOf, step, closeTerm, startPolling, statusOf, STATUS_TEXT, setTab, interrupt, closeReview, closeTask, enableNotifications } from "./lib/store.svelte.js";
  import Sidebar from "./lib/Sidebar.svelte";
  import Feed from "./lib/Feed.svelte";
  import SuperBar from "./lib/SuperBar.svelte";
  import Live from "./lib/Live.svelte";
  import Composer from "./lib/Composer.svelte";
  import Queued from "./lib/Queued.svelte";
  import Activity from "./lib/Activity.svelte";
  import Approvals from "./lib/Approvals.svelte";
  import TermPanel from "./lib/TermPanel.svelte";
  import Diff from "./lib/Diff.svelte";
  import Palette from "./lib/Palette.svelte";
  import PhonePanel from "./lib/PhonePanel.svelte";
  import EnvPanel from "./lib/EnvPanel.svelte";
  import HeavyPanel from "./lib/HeavyPanel.svelte";
  import ModelPanel from "./lib/ModelPanel.svelte";
  import Icon from "./lib/Icon.svelte";
  import PrInbox from "./lib/PrInbox.svelte";
  import Kanban from "./lib/Kanban.svelte";
  import ConfirmButton from "./lib/ConfirmButton.svelte";

  onMount(startPolling);

  const hm = () => new Date().toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  let clock = $state(hm());
  $effect(() => { const t = setInterval(() => (clock = hm()), 15000); return () => clearInterval(t); });

  $effect(() => {
    document.documentElement.dataset.theme = S.theme;
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", S.theme === "dark" ? "#0a0a09" : "#ece7d9");
  });

  const p = $derived(projectOf(S.channel));
  const subtitle = $derived(S.channel === GENERAL ? "Luna · the master"
    : superOf(S.channel) ? superOf(S.channel).what
    : !isProject(S.channel) ? "deploys of every app"
    : p ? `${STATUS_TEXT[statusOf(p)]}${S.activity?.leader.model ? " · " + S.activity.leader.model : ""}`
      + (S.activity?.workers.length ? ` · ${S.activity.workers.length} workers` : "")
    : "");
  const proj = $derived(isProject(S.channel));
  const st = $derived(p ? statusOf(p) : null);
  const awake = $derived(!!S.activity?.leader.pane || st === "working");
  const pending = $derived(S.requests.length + S.superRequests.length + S.privileges.length);

  function onKey(e) {
    const k = e.key;
    if ((e.ctrlKey || e.metaKey) && (k === "k" || k === "K")) { e.preventDefault(); S.palette = !S.palette; return; }
    if (e.altKey && (k === "ArrowUp" || k === "ArrowDown")) { e.preventDefault(); step(k === "ArrowUp" ? -1 : 1); return; }
    if (k === "Escape") {
      if (S.palette) S.palette = false;
      else if (S.sheet) S.sheet = null;
      else if (S.phone) S.phone = false;
      else if (S.envs) S.envs = null;
      else if (S.heavyOpen) S.heavyOpen = false;
      else if (S.modelsOpen) S.modelsOpen = false;
      else if (S.task) closeTask();
      else if (S.review) closeReview();
      else if (S.term) closeTerm();
      else if (S.drawer) S.drawer = false;
      else if (S.view === "activity") S.view = "chat";
      else if (S.page !== "chat") S.page = "chat";
      else return;
      e.preventDefault();
    }
  }
</script>

<svelte:window onkeydown={onKey} />

<div class="app" data-view={S.view} class:drawer={S.drawer} class:prs={S.page !== "chat"} class:has-term={!!S.term}>
  <aside class="side"><Sidebar /></aside>

  <main class="center">
    <!-- the file header of the launcher: decoration, the channel and the state are said below it -->
    <div class="file-strip" aria-hidden="true">ITEM #RAID-04 · LOG {clock}</div>
    {#if S.page === "prs"}
    <Approvals />
    <PrInbox />
    {:else if S.page === "kanban"}
    <Approvals />
    <Kanban />
    {:else}
    <header class="top">
      <button class="icon-btn phone-only" aria-label="Projects" onclick={() => (S.view = "list")}>
        <Icon name="back" />{#if pending}<span class="dot-badge"></span>{/if}
      </button>
      <div class="top-title">
        <h1>#{label(S.channel)}{#if p && p.alias !== p.project}<span class="top-full">{p.project}</span>{/if}</h1>
        <p class="top-sub">{#if st}<span class="dot small {st}"></span>{/if}{subtitle}</p>
      </div>
      {#if proj}
        <div class="tabs" role="tablist" aria-label="View">
          <button role="tab" class="tab" class:sel={S.tab === "live"} aria-selected={S.tab === "live"} onclick={() => setTab("live")}>Live</button>
          <button role="tab" class="tab" class:sel={S.tab === "channel"} aria-selected={S.tab === "channel"} onclick={() => setTab("channel")}>Channel</button>
        </div>
        {#if awake}{#key S.channel}<ConfirmButton class="icon-btn esc-btn" ask="Stop?" title="Interrupt the leader (Esc)" label="Interrupt" onconfirm={() => interrupt()}><Icon name="stop" size={18} /></ConfirmButton>{/key}{/if}
      {/if}
      {#if S.offline}<span class="offline" title="the server does not answer; retrying">offline</span>{/if}
      {#if S.notify === "default"}<button class="icon-btn" title="Notify me when something waits (Approve / Deny)"
        aria-label="Turn on notifications" onclick={enableNotifications}><Icon name="bell" /></button>{/if}
      <button class="icon-btn desktop-only" title="Search (Ctrl+K)" aria-label="Search" onclick={() => (S.palette = true)}><Icon name="search" /></button>
      <button class="icon-btn act-toggle" title="Activity" aria-label="Activity"
        onclick={() => { if (matchMedia("(max-width: 759px)").matches) S.view = "activity"; else S.drawer = !S.drawer; }}><Icon name="pulse" /></button>
    </header>
    <Approvals />
    {#if superOf(S.channel)}{#key S.channel}<SuperBar />{/key}{/if}
    {#if proj && S.tab === "live"}<Live />{:else}<Feed />{/if}
    <Queued />
    <Composer />
    {/if}
  </main>

  <aside class="act">
    <header class="act-head">
      <button class="icon-btn phone-only" aria-label="Back to the conversation" onclick={() => (S.view = "chat")}><Icon name="back" /></button>
      <h2>Activity</h2>
      <button class="icon-btn drawer-only" aria-label="Close" onclick={() => (S.drawer = false)}><Icon name="x" /></button>
    </header>
    <Activity />
  </aside>
  {#if S.drawer}<button class="scrim" aria-label="Close activity" onclick={() => (S.drawer = false)}></button>{/if}

  <TermPanel />
  <Diff />
</div>

<Palette />
{#if S.phone}<PhonePanel />{/if}
{#if S.envs}<EnvPanel />{/if}
{#if S.heavyOpen}<HeavyPanel />{/if}
{#if S.modelsOpen}<ModelPanel />{/if}
{#if S.newBuild}<button class="new-build" onclick={() => location.reload()}>New version ready. Tap to update</button>{/if}

{#if S.sheet}
  <div class="overlay" role="presentation" onclick={e => e.target === e.currentTarget && (S.sheet = null)}>
    <div class="sheet" role="dialog" aria-label={S.sheet.title}>
      <header class="sheet-head"><h2>{S.sheet.title}</h2>
        <button class="icon-btn" aria-label="Close" onclick={() => (S.sheet = null)}><Icon name="x" /></button></header>
      <pre class="sheet-text">{S.sheet.text}</pre>
    </div>
  </div>
{/if}

<div class="toasts" aria-live="polite">
  {#each S.toasts as t (t.id)}<div class="toast {t.kind}">{t.text}</div>{/each}
</div>
