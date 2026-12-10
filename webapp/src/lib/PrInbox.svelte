<script>
  // The "Pull requests" page (it takes the place of the conversation).
  import { S, refreshPrs } from "./store.svelte.js";
  import { failedLine, keyOf, ordered } from "./prs.js";
  import PrCard from "./PrCard.svelte";
  import Icon from "./Icon.svelte";

  const list = $derived(ordered(S.prs));
  const failed = $derived(failedLine(S.prsFailed));
</script>

<header class="top">
  <button class="icon-btn phone-only" aria-label="Projects" onclick={() => (S.view = "list")}><Icon name="back" /></button>
  <div class="top-title">
    <h1>Pull requests</h1>
    <p class="top-sub">{S.prs ? `${S.prs.length} open` : "your inbox"}</p>
  </div>
  {#if S.offline}<span class="offline" title="the server does not answer; retrying">offline</span>{/if}
  <button class="btn small" onclick={() => refreshPrs()}>Refresh</button>
</header>

<div class="feed pr-feed">
  {#if S.prsState === "missing"}
    <div class="feed-empty"><p class="feed-empty-title">Not available yet</p>
      <p>This server does not have the pull request inbox yet. Update dev raid on the server.</p></div>
  {:else}
    {#if S.prsState === "error"}<p class="pr-error" role="alert">Could not load the pull requests: {S.prsError}</p>{/if}
    {#if failed}<p class="pr-failed">{failed}</p>{/if}
    {#each list as pr (keyOf(pr))}
      <PrCard {pr} />
    {:else}
      {#if S.prs}
        <div class="feed-empty"><p class="feed-empty-title">No open pull requests</p><p>New ones show up here.</p></div>
      {:else if S.prsState !== "error"}
        <div class="feed-empty"><p>Loading…</p></div>
      {/if}
    {/each}
  {/if}
</div>
