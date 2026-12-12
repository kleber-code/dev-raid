<script>
  // Messages waiting because the leader is busy: ONE quiet line above the message box ("3 waiting"), never a stack.
  // They go together as one message (Send now = all of them; Stop and send = Esc first). Tap the count to see them.
  import { S, isProject, sendNow } from "./store.svelte.js";
  import ConfirmButton from "./ConfirmButton.svelte";

  let sending = $state(false), open = $state(false);
  const a = $derived(isProject(S.channel) && S.activity?.project === S.channel ? S.activity : null);
  const queue = $derived(a?.leader.queue || []);
  const last = $derived(queue.at(-1));
  const who = m => (m.from === "human" ? "you" : m.from);

  async function go(stop) {
    if (sending) return;
    sending = true;
    await sendNow(a.project, "", stop);
    sending = false; open = false;
  }
</script>

{#if queue.length}
  <div class="queued" aria-label="Messages waiting">
    <div class="queued-line">
      <button type="button" class="queued-count" aria-expanded={open} title="Show the waiting messages" onclick={() => (open = !open)}>
        <span class="queued-dot" aria-hidden="true"></span>{queue.length} waiting
      </button>
      <span class="queued-text" title={last.text}><b>{who(last)}</b> {last.text}</span>
      {#if a.leader.state === "working"}
        <ConfirmButton class="link-btn" ask="Stop it?" title="Interrupt the leader (Esc), then send" label="Stop and send" onconfirm={() => go(true)}>Stop and send</ConfirmButton>
      {/if}
      <button type="button" class="link-btn strong" disabled={sending} title="Send them now, as one message (Ctrl+Enter also sends now)"
        onclick={() => go(false)}>{sending ? "Sending…" : "Send now"}</button>
    </div>
    {#if open}
      <ul class="queued-list">
        {#each queue as m (m.id)}<li><b>{who(m)}</b> {m.text}</li>{/each}
      </ul>
    {/if}
  </div>
{/if}
