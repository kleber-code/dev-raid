<script>
  import { get, post } from "./api.js";
  import { run } from "./ui.svelte.js";
  let { proj, reload } = $props();
  let open = $state(null), log = $state("");
  async function show(r) {
    if (open === r.id) { open = null; return; }
    open = r.id; log = "loading the deploy log…";
    const d = await run(() => get(`deploy-log?project=${encodeURIComponent(proj.name)}&release=${encodeURIComponent(r.id)}`));
    log = d ? (d.text || "(empty)") : "could not load the log";
  }
  async function redeploy() { if (confirm(`Redeploy ${proj.app} now?`)) { await run(() => post("redeploy", { project: proj.name }), "redeploy requested"); reload(); } }
  async function rollback(r) { if (confirm(`ROLL BACK ${proj.app} to ${r.versao.slice(0, 7)}? This changes production.`)) { await run(() => post("rollback", { project: proj.name, release: r.id }), "rollback requested"); reload(); } }
</script>
{#if !proj.app}
  <p class="muted">This project isn't linked to a Satela app.</p>
  <p class="muted">On the server: <code>raidpoint satela link {proj.name} &lt;app&gt;</code></p>
{:else}
  <div class="row"><b class="grow">{proj.app}</b><button class="btn" onclick={redeploy}>Redeploy</button></div>
  {#if proj.deploys_error}<p class="st-falhou">{proj.deploys_error}</p>{/if}
  <div class="list">
    {#each proj.deploys || [] as r (r.id)}
      <button class="item" onclick={() => show(r)}>
        <span class="grow"><span class="name">{r.versao.slice(0, 7)} <span class="st-{r.estado}">{r.estado}</span></span>
          <span class="muted sub">{(r.criada_em || "").slice(0, 16).replace("T", " ")} · {(r.mensagem || "").split("\n")[0]}</span></span>
      </button>
      {#if open === r.id}
        <pre class="log">{log}</pre>
        {#if r.pode_voltar_para_ela}<button class="btn danger sm" onclick={() => rollback(r)}>Roll back to this version</button>{/if}
      {/if}
    {/each}
  </div>
{/if}
<style>
  .row { display: flex; align-items: center; gap: 10px; margin-bottom: 12px; }
  .list { display: flex; flex-direction: column; gap: 6px; }
  .item { display: flex; padding: 12px 14px; border: 0; border-radius: 12px; background: var(--card); text-align: left; }
  .name { display: block; font-weight: 600; } .sub { display: block; font-size: 13px; }
  .log { max-height: 50dvh; }
</style>
