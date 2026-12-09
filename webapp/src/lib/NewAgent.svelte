<script>
  import { post } from "./api.js";
  import { run } from "./ui.svelte.js";
  let { proj, presets, onclose, reload } = $props();
  let agent = $state(presets[0]?.name || ""), worktree = $state(true), prompt = $state("");
  async function go() {
    const r = await run(() => post("spawn", { project: proj.name, agent, worktree, prompt }), `${agent} opened`);
    if (r) { onclose(); reload(); }
  }
</script>
<form onsubmit={e => { e.preventDefault(); go(); }} class="form">
  <label>Agent<select bind:value={agent}>{#each presets as p}<option value={p.name}>{p.name}</option>{/each}</select></label>
  <label class="check"><input type="checkbox" bind:checked={worktree}> Its own git worktree (recommended for parallel work)</label>
  <label>First task (optional)<textarea bind:value={prompt} rows="4" placeholder="e.g. review the open PR and fix the failing test"></textarea></label>
  <button class="btn primary">Open agent</button>
</form>
<style>
  .form { display: flex; flex-direction: column; gap: 14px; }
  label { display: flex; flex-direction: column; gap: 6px; color: var(--muted); font-size: 14px; }
  .check { flex-direction: row; align-items: center; gap: 10px; color: var(--text); }
  .check input { width: 20px; height: 20px; }
</style>
