<script>
  // Which model everybody uses (raidpoint/models.py): one tap for a ready-made mode, or role by role and project by project.
  // New agents start on the choice at once; a running leader moves when it is idle.
  import { onMount } from "svelte";
  import { S, toast } from "./store.svelte.js";
  import { get, post } from "./api.js";
  import Icon from "./Icon.svelte";

  const ROLES = [["leader", "Leaders"], ["worker", "Workers"], ["thinker", "Deep questions"]];
  let v = $state(null), err = $state(""), busy = $state(false);
  const close = () => (S.modelsOpen = false);
  const name = link => v.options.find(o => o.link === link)?.name || link || "none available";
  const agy = $derived(!!v && [v.all.leader, v.all.worker, ...v.projects.flatMap(p => Object.values(p.own))].some(l => l?.startsWith("agy:")));

  async function load() {
    if (busy) return;
    try { const r = await get("models"); if (!busy) { v = r; err = ""; } } catch (e) { if (!v) err = e.message; }
  }
  async function change(body, said) {
    busy = true;
    try { v = await post("models", body); toast(said); }
    catch (e) { toast(e.message, "error"); v = { ...v }; }
    finally { busy = false; }
  }
  onMount(() => { load(); const t = setInterval(load, 10000); return () => clearInterval(t); });
</script>

{#snippet choose(tier, project, value, text, none)}
  <select class="kb-select" aria-label={text} disabled={busy} {value}
    onchange={e => change({ tier, link: e.currentTarget.value, project }, "Saved")}>
    <option value="">{none}</option>
    {#each v.options as o (o.link)}<option value={o.link}>{o.name}{o.ok ? "" : " (not available now)"}</option>{/each}
  </select>
{/snippet}

<div class="overlay" role="presentation" onclick={e => e.target === e.currentTarget && close()}>
  <div class="sheet phone-sheet" role="dialog" aria-label="Models">
    <header class="sheet-head"><h2>Models</h2>
      <button class="icon-btn" aria-label="Close" onclick={close}><Icon name="x" /></button></header>
    <div class="phone-body">
      {#if v}
        <h3 class="phone-title">Everybody</h3>
        <div class="model-modes">
          {#each v.modes as m (m.id)}
            <button class="model-mode" aria-pressed={v.mode === m.id} disabled={busy} onclick={() => change({ mode: m.id }, `Everybody: ${m.name}`)}>
              <b>{m.name}</b><small>{m.what}</small></button>
          {/each}
        </div>
        {#if agy}<p class="phone-help">agy has a small quota. When it ends, its agents go on with Sonnet.</p>{/if}
        <p class="phone-help">GLM and DeepSeek run through OpenRouter: its key must be set on this server.</p>

        <h3 class="phone-title">By role</h3>
        <ul class="phone-list">
          {#each ROLES as [tier, title] (tier)}
            <li><span class="phone-info"><b>{title}</b><small>now: {name(v.using[tier])}</small></span>
              {@render choose(tier, "", v.all[tier] || "", title, "Automatic")}</li>
          {/each}
        </ul>

        <h3 class="phone-title">By project</h3>
        <p class="phone-help">A button above clears these.</p>
        <ul class="phone-list">
          {#each v.projects as p (p.project)}
            <li class="model-proj"><span class="phone-info"><b>#{p.alias}</b>
                <small>{!p.now ? `asleep, wakes on ${name(p.next)}` : p.moving ? `on ${name(p.now)}, moves to ${name(p.next)} when idle` : `on ${name(p.now)}`}</small></span>
              <span class="model-pair">
                <label><small>Leader</small>{@render choose("leader", p.project, p.own.leader || "", `Leader of ${p.alias}`, "Same as all")}</label>
                <label><small>Workers</small>{@render choose("worker", p.project, p.own.worker || "", `Workers of ${p.alias}`, "Same as all")}</label>
              </span></li>
          {/each}
        </ul>
      {:else if err}<p class="phone-note" role="alert">{err}</p>
      {:else}<p class="phone-note">Loading…</p>{/if}
    </div>
  </div>
</div>
