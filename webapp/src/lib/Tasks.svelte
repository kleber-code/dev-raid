<script>
  import { post } from "./api.js";
  import { run } from "./ui.svelte.js";
  let { proj, presets, reload } = $props();
  let text = $state(""), agent = $state(""), open = $state(null);
  const ICON = { todo: "·", doing: "…", done: "✓", blocked: "!" };
  async function add() { const t = text.trim(); if (!t) return; text = ""; await run(() => post("task", { project: proj.name, title: t }), "task added"); reload(); }
  async function night() {
    if (proj.night) { if (confirm("Stop the night shift? Agents already working keep going.")) await run(() => post("night", { project: proj.name, on: false }), "night shift stopped"); }
    else await run(() => post("night", { project: proj.name, on: true, agent: agent || presets[0]?.name }), "night shift ON");
    reload();
  }
  async function del(t) { if (confirm(`Delete “${t.title}”?`)) { await run(() => post("task/delete", { project: proj.name, id: t.id }), "deleted"); open = null; reload(); } }
</script>

<div class="card night">
  <div class="grow"><b>Night shift</b><div class="muted">{proj.night ? "ON — agents pick up open tasks and report in Team" : "Off. Agents work through the open tasks while you're away."}</div></div>
  {#if !proj.night}<select bind:value={agent}>{#each presets as p}<option value={p.name}>{p.name}</option>{/each}</select>{/if}
  <button class="switch" class:on={proj.night} onclick={night} aria-label="Night shift"></button>
</div>

<form class="add" onsubmit={e => { e.preventDefault(); add(); }}>
  <input bind:value={text} placeholder="New task, e.g. fix the login page on mobile" enterkeyhint="done">
  <button class="btn primary">Add</button>
</form>

{#if !proj.tasks.length}<p class="muted">No tasks yet.</p>{/if}
<div class="list">
  {#each [...proj.tasks].reverse() as t (t.id)}
    <button class="item" onclick={() => (open = open === t.id ? null : t.id)}>
      <span class="ic st-{t.status}">{ICON[t.status] || "?"}</span>
      <span class="grow"><span class="name">{t.title}</span><span class="muted sub">{t.status}{t.owner ? " · " + t.owner : ""}</span></span>
    </button>
    {#if open === t.id}
      <div class="detail">
        {#if t.result}<div class="label">Result</div><pre>{t.result}</pre>{/if}
        {#if t.detail}<div class="label">Details</div><pre>{t.detail}</pre>{/if}
        <div class="muted">by {t.by} · id {t.id}</div>
        <button class="btn danger sm" onclick={() => del(t)}>Delete</button>
      </div>
    {/if}
  {/each}
</div>

<style>
  .night { display: flex; align-items: center; gap: 12px; }
  .night select { max-width: 130px; }
  .add { display: flex; gap: 8px; margin: 14px 0; }
  .add input { flex: 1; }
  .list { display: flex; flex-direction: column; gap: 6px; }
  .item { display: flex; gap: 12px; align-items: center; padding: 12px 14px; border: 0; border-radius: 12px; background: var(--card); text-align: left; }
  .ic { width: 18px; text-align: center; font-size: 18px; }
  .name { display: block; font-weight: 600; } .sub { display: block; font-size: 13px; }
  .detail { margin: -2px 0 8px 30px; display: flex; flex-direction: column; gap: 6px; }
  .label { font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: .06em; }
</style>
