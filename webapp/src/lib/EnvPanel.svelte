<script>
  // "Secrets and envs" of one project: secrets (for its agents) and the env vars of its Satela app (the live site).
  // Values are write-only: the server sends names, and the value of an app setting only when it is not a secret.
  import { onMount } from "svelte";
  import { S, toast, label } from "./store.svelte.js";
  import { get, post } from "./api.js";
  import { parseEntry } from "./envs.js";
  import Icon from "./Icon.svelte";
  import ConfirmButton from "./ConfirmButton.svelte";

  const project = S.envs;                       // fixed while the panel is open
  let d = $state(null), error = $state(""), busy = $state(false);
  let name = $state(""), value = $state("");
  const exists = $derived(name.trim() && d ? [d.secrets.includes(name.trim()) && "a secret", d.env.some(e => e.name === name.trim()) && "an app setting"].filter(Boolean) : []);

  async function load() {
    try { d = await get("envs", { project }); error = ""; } catch (e) { error = e.message; }
  }
  async function change(body, done) {
    if (busy) return;
    busy = true;
    try { const r = await post("envs", { project, ...body }); toast(`${r.names.join(", ")}: ${done}`); if (body.set) { name = ""; value = ""; } await load(); }
    catch (e) { toast(e.message, "error"); }
    busy = false;
  }
  function save(where) {
    let set;
    try { set = parseEntry(name, value); } catch (e) { toast(e.message, "error"); return; }
    change({ where, set }, where === "app" ? "saved, the app is building a new version" : "saved");
  }
  onMount(load);
</script>

<div class="overlay" role="presentation" onclick={e => e.target === e.currentTarget && !value && (S.envs = null)}>
  <div class="sheet phone-sheet" role="dialog" aria-label="Secrets and envs">
    <header class="sheet-head"><h2>Secrets and envs · #{label(project)}</h2>
      <button class="icon-btn" aria-label="Close" onclick={() => (S.envs = null)}><Icon name="x" /></button></header>
    <div class="phone-body">
      <form class="phone-form env-form" onsubmit={e => { e.preventDefault(); save("secrets"); }}>
        <label>Name<input bind:value={name} maxlength="128" autocomplete="off" autocapitalize="characters" spellcheck="false" placeholder="API_KEY" /></label>
        <label>Value<textarea bind:value rows="3" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="the value, or many NAME=value lines with the name empty"></textarea></label>
        {#if exists.length}<p class="phone-note">This name is already {exists.join(" and ")}. Saving there replaces it.</p>{/if}
        <div class="btn-row">
          <button class="btn ok" disabled={busy}>Save secret</button>
          {#if d?.app}<ConfirmButton class="btn" ask="Tap again: updates the live app" disabled={busy} onconfirm={() => save("app")}>Save in the app</ConfirmButton>{/if}
        </div>
      </form>
      <p class="phone-help">A secret is for the agents: they see the name, never the value.{#if d?.app}{" "}The app setting goes to {d.app} and starts a new version.{/if}</p>
      {#if error}<p class="phone-note" role="alert">Could not read them: {error}</p>{/if}

      {#snippet row(n, v, where)}
        <li>
          <div class="phone-info"><b class="env-name">{n}</b>{#if v}<small>{v}</small>{/if}</div>
          <ConfirmButton class="btn bad small" ask="Remove?" label={`Remove ${n}`} disabled={busy}
            onconfirm={() => change({ where, remove: n }, where === "app" ? "removed, the app is building a new version" : "removed")}>Remove</ConfirmButton>
        </li>
      {/snippet}
      {#if d}
        <h3 class="phone-title">Secrets ({d.secrets.length})</h3>
        <ul class="phone-list">{#each d.secrets as n (n)}{@render row(n, "", "secrets")}{:else}<li class="phone-note">No secrets yet.</li>{/each}</ul>
        <h3 class="phone-title">App settings{#if d.app}{" "}· {d.app} ({d.env.length}){/if}</h3>
        {#if !d.app}<p class="phone-note">This project has no app on Satela.</p>
        {:else if d.env_error}<p class="phone-note" role="alert">Satela did not answer: {d.env_error}</p>
        {:else}<ul class="phone-list">{#each d.env as e (e.name)}{@render row(e.name, e.value, "app")}{:else}<li class="phone-note">No settings yet.</li>{/each}</ul>{/if}
      {:else if !error}<p class="phone-note">Loading…</p>{/if}
    </div>
  </div>
</div>
