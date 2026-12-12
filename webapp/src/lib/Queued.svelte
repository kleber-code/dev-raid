<script>
  // Messages waiting because the leader is busy, above the message box: each can be sent now, or after Esc.
  import { S, isProject, sendNow } from "./store.svelte.js";
  import ConfirmButton from "./ConfirmButton.svelte";

  let sending = $state("");
  const a = $derived(isProject(S.channel) && S.activity?.project === S.channel ? S.activity : null);
  const queue = $derived(a?.leader.queue || []);

  async function go(id, stop) {
    if (sending) return;
    sending = id;
    await sendNow(a.project, id, stop);
    sending = "";
  }
</script>

{#if queue.length}
  <ul class="queued" aria-label="Queued messages">
    {#each queue as m (m.id)}
      <li>
        <span class="queued-mark">queued</span>
        <span class="queued-text" title={m.text}><b>{m.from === "human" ? "you" : m.from}</b> {m.text}</span>
        {#if a.leader.state === "working"}
          <ConfirmButton class="btn small" ask="Stop it?" title="Interrupt the leader (Esc), then send" label="Stop and send" onconfirm={() => go(m.id, true)}>Stop and send</ConfirmButton>
        {/if}
        <button type="button" class="btn small ok" disabled={!!sending} onclick={() => go(m.id, false)}>{sending === m.id ? "Sending…" : "Send now"}</button>
      </li>
    {/each}
  </ul>
{/if}
