<script>
  // The Diff and Compare views (over the conversation, like the terminal). Diff: a worker branch against its base
  // (/api/diff), files on the left, the unified diff with +/- colours; click a line to comment and the comment goes to
  // the worker ("file:line — comment", or to the leader when the worker is gone). Compare: the variants of one task side
  // by side (/api/compare); keep one and the others stop and lose their worktrees (branches stay).
  import { get } from "./api.js";
  import { S, closeReview, openDiff, comment, pickVariant, label } from "./store.svelte.js";
  import Icon from "./Icon.svelte";

  let data = $state(null), err = $state(""), loading = $state(false), file = $state(0);
  let at = $state(null), draft = $state(""), sending = $state(false);
  const r = $derived(S.review);

  async function load() {
    const cur = S.review;
    if (!cur) return;
    loading = true; err = ""; data = null; file = 0; at = null;
    try {
      const d = cur.mode === "diff" ? await get("diff", { project: cur.project, branch: cur.branch })
        : await get("compare", { group: cur.group });
      if (S.review === cur) data = d;
    } catch (e) { if (S.review === cur) err = e.message; }
    finally { if (S.review === cur) loading = false; }
  }
  $effect(() => { if (r) load(); });

  const files = $derived(r?.mode === "diff" && data ? data.files : []);
  const cur = $derived(files[file]);
  const lineNo = l => l.n ?? l.o;

  function choose(l, i) {
    if (l.t === "@") return;
    at = at?.i === i ? null : { i, line: lineNo(l), path: cur.path }; draft = "";
  }
  async function send() {
    if (!draft.trim() || !at) return;
    sending = true;
    if (await comment(r.project, r.branch, at.path, at.line, draft.trim())) { at = null; draft = ""; }
    sending = false;
  }
  async function pick(v) {
    if (!confirm(`Keep variant ${v.variant} (${v.branch})? The other variants stop and their worktrees are removed (branches stay).`)) return;
    if (await pickVariant(data.group, v.variant)) load();
  }
  const statusClass = s => ({ completed: "ok", running: "info", partial: "warn", failed: "bad", interrupted: "warn", stalled: "warn", blocked: "warn" }[s] || "muted");
</script>

{#if r}
  <section class="review-panel" aria-label={r.mode === "diff" ? `Diff of ${r.branch}` : "Compare variants"}>
    <header class="review-head">
      <Icon name="diff" />
      {#if r.mode === "diff"}
        <span class="review-title">{r.branch}</span>
        <span class="review-sub">#{label(r.project)}{#if data} · vs {data.base} · {data.files.length} files ·
          <span class="plus">+{data.files.reduce((a, f) => a + f.add, 0)}</span>
          <span class="minus">−{data.files.reduce((a, f) => a + f.del, 0)}</span>{/if}</span>
      {:else}
        <span class="review-title">Variants {r.group}</span>
        <span class="review-sub">#{label(r.project)}{#if data} · {data.task.split("\n")[0]}{/if}</span>
      {/if}
      <button class="icon-btn" title="Close (Esc)" aria-label="Close" onclick={closeReview}><Icon name="x" /></button>
    </header>

    {#if loading}<div class="review-empty">Loading…</div>
    {:else if err}<div class="review-empty bad-text">{err}</div>
    {:else if data && r.mode === "diff"}
      {#if !files.length}<div class="review-empty">No changes against {data.base}.</div>
      {:else}
        <div class="diff-body">
          <nav class="diff-files" aria-label="Changed files">
            {#each files as f, i}
              <button class:sel={i === file} onclick={() => { file = i; at = null; }} title={f.path}>
                <span class="diff-path">{f.path}</span><span class="plus">+{f.add}</span><span class="minus">−{f.del}</span>
              </button>
            {/each}
            {#if data.truncated}<p class="diff-note">The diff is big: only the first {Math.round(data.files.length)} files fit.</p>{/if}
          </nav>
          <div class="diff-code" role="table" aria-label="Diff of {cur?.path}">
            {#if cur?.binary}<div class="review-empty">Binary file.</div>{/if}
            {#each cur?.lines || [] as l, i}
              <button class="dl t{l.t === '+' ? 'add' : l.t === '-' ? 'del' : l.t === '@' ? 'hunk' : 'ctx'}" class:sel={at?.i === i}
                onclick={() => choose(l, i)} title={l.t === "@" ? "" : "Comment on this line"}>
                <span class="ln">{l.o ?? ""}</span><span class="ln">{l.n ?? ""}</span>
                <span class="sign">{l.t === "@" ? "" : l.t}</span><span class="code">{l.text}</span>
              </button>
              {#if at?.i === i}
                <form class="dl-comment" onsubmit={e => { e.preventDefault(); send(); }}>
                  <label for="dc">{at.path}:{at.line} —</label>
                  <!-- svelte-ignore a11y_autofocus -->
                  <input id="dc" bind:value={draft} placeholder="comment for the worker" autofocus maxlength="1500" />
                  <button class="btn small ok" disabled={sending || !draft.trim()}>Send</button>
                  <button type="button" class="btn small" onclick={() => (at = null)}>Cancel</button>
                </form>
              {/if}
            {/each}
          </div>
        </div>
      {/if}
    {:else if data}
      <div class="compare">
        {#each data.variants as v (v.variant)}
          <article class="variant" class:picked={v.picked}>
            <header><b>Variant {v.variant}</b><span class="badge {statusClass(v.status)}">{v.status}</span>
              {#if v.picked}<span class="badge ok">picked</span>{/if}</header>
            <p class="hint">{v.hint}</p>
            <p class="mono">{v.branch || "(no branch)"}</p>
            <p>{v.files_changed} files · <span class="plus">+{v.added}</span> <span class="minus">−{v.deleted}</span></p>
            {#if v.checks}<p class="hint">checks: {v.checks.map(c => (c.ok ? "ok " : "FAILED ") + c.cmd).join(", ")}</p>{/if}
            {#if v.summary}<pre class="variant-sum">{v.summary}</pre>{/if}
            {#if v.files.length}<details><summary>files</summary><ul>{#each v.files as f}<li class="mono">{f}</li>{/each}</ul></details>{/if}
            <div class="btn-row">
              {#if v.branch}<button class="btn small" onclick={() => openDiff(data.project, v.branch)}>Diff</button>{/if}
              {#if !data.picked && v.branch}<button class="btn small ok" onclick={() => pick(v)}>Keep this one</button>{/if}
            </div>
          </article>
        {/each}
      </div>
    {/if}
  </section>
{/if}
