<script>
  // Under the header of #root / #home: the status chip (with the time left) and the task of the current session.
  import { chat, superOf, S } from "./store.svelte.js";
  import { chipOf } from "./supers.js";

  let open = $state(false), now = $state(Date.now() / 1000);
  $effect(() => { const t = setInterval(() => (now = Date.now() / 1000), 15000); return () => clearInterval(t); });
  const x = $derived(superOf(S.channel));
  const chip = $derived(x && chipOf(x, now));
</script>

{#if x}
  <section class="super-bar" class:blocked={x.session === "blocked"} aria-label="@{x.target} status">
    <span class="badge status {chip.cls}">{chip.text}</span>
    {#if x.task}
      <button class="super-task" class:open aria-expanded={open} title="the task of this session" onclick={() => (open = !open)}><b>Task</b> {x.task}</button>
    {:else}<span class="super-task none">No task now.</span>{/if}
    {#if x.session === "blocked"}
      <p class="super-error">Cannot start: {x.error}. Log in again, then try again: the task is kept.</p>
      <button class="btn small" onclick={() => chat("try again", S.channel)}>Try again</button>
    {/if}
  </section>
{/if}
