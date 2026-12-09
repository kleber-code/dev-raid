<script>
  import { post } from "./api.js";
  import { run } from "./ui.svelte.js";
  let { proj, reload } = $props();
  let text = $state(""), to = $state("all"), box;
  const agents = $derived(proj.panes.filter(p => p.agent));
  const when = ts => new Date(ts * 1000).toLocaleString([], { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
  async function send() { const t = text.trim(); if (!t) return; text = ""; await run(() => post("team", { project: proj.name, to, text: t })); reload(); }
  $effect(() => { proj.team.length; queueMicrotask(() => box && (box.scrollTop = box.scrollHeight)); });
</script>
<div class="wrap">
  <div class="chat" bind:this={box}>
    {#if !proj.team.length}<p class="muted">No messages yet. Agents post here when they finish, get blocked or need you.</p>{/if}
    {#each proj.team as m (m.id)}
      <div class="msg" class:me={m.from === "human"}>
        <span class="who">{m.from === "human" ? "you" : m.from} → {m.to === "human" ? "you" : m.to} · {when(m.ts)}</span>{m.text}
      </div>
    {/each}
  </div>
  <form class="composer" onsubmit={e => { e.preventDefault(); send(); }}>
    <select bind:value={to}><option value="all">Everyone</option>{#each agents as a}<option value={a.title}>{a.title}</option>{/each}</select>
    <input bind:value={text} placeholder="Message…" enterkeyhint="send">
    <button class="btn primary">Send</button>
  </form>
</div>
<style>
  .wrap { display: flex; flex-direction: column; height: 100%; min-height: 60dvh; }
  .chat { flex: 1; overflow: auto; display: flex; flex-direction: column; gap: 8px; padding-bottom: 8px; }
  .msg { max-width: 88%; padding: 9px 13px; border-radius: 14px; background: var(--card); white-space: pre-wrap; overflow-wrap: anywhere; }
  .msg.me { align-self: flex-end; background: #45475a; }
  .who { display: block; font-size: 12px; color: var(--muted); }
  .composer { display: flex; gap: 6px; position: sticky; bottom: 0; padding-top: 8px; background: var(--panel); }
  .composer input { flex: 1; min-width: 0; } .composer select { max-width: 34%; }
</style>
