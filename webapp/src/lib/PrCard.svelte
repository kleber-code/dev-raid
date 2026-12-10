<script>
  // One pull request: what it is, if it is safe, and the three answers (Approve · Fix · Reject).
  import { onDestroy } from "svelte";
  import { prAction } from "./store.svelte.js";
  import { ARM_MS, actionBody, approveLabel, approveTap, buttons, canSendFix, chips, note, safeUrl } from "./prs.js";
  import ConfirmButton from "./ConfirmButton.svelte";

  let { pr } = $props();
  let armedAt = $state(0), busy = $state(false), fixing = $state(false), text = $state(""), timer;
  const can = $derived(buttons(pr, busy));
  const diff = $derived(safeUrl(pr.diff_url)), web = $derived(safeUrl(pr.url));
  const focus = el => el.focus();

  function disarm() { clearTimeout(timer); armedAt = 0; }
  async function send(action, comment) {
    busy = true;
    const ok = await prAction(actionBody(pr, action, comment));
    busy = false;
    if (ok && action === "fix") { fixing = false; text = ""; }
  }
  function approve() {
    const t = approveTap(pr, armedAt, Date.now());
    if (t.run) { disarm(); send("approve"); return; }
    if (t.armedAt !== armedAt) { clearTimeout(timer); timer = setTimeout(disarm, ARM_MS); armedAt = t.armedAt; }
  }
  onDestroy(disarm);
</script>

<article class="pr" class:high={pr.risk === "high"} aria-label="{pr.alias || pr.project} #{pr.number}">
  <header class="pr-head">
    <span class="badge info">{pr.alias || pr.project}</span>
    <span class="pr-num">#{pr.number}</span>
    {#if pr.author}<span class="pr-meta">by {pr.author}</span>{/if}
  </header>
  <h2 class="pr-title">{pr.title}</h2>
  {#if pr.summary}<p class="pr-sum">{pr.summary}</p>{/if}
  <div class="pr-chips">
    {#each chips(pr) as c (c.text)}<span class="badge {c.kind}">{c.text}</span>{/each}
  </div>
  {#if pr.risk === "high" && pr.risk_why}<p class="pr-why"><b>Why high risk:</b> {pr.risk_why}</p>{/if}
  {#if pr.deploys}<p class="pr-deploy">🚀 <b>This deploys to production</b> when you approve.</p>{/if}
  {#if pr.review?.text}
    <details class="extra"><summary>Review notes</summary><div class="card-text">{pr.review.text}</div></details>
  {/if}
  <div class="pr-links">
    {#if diff}<a class="btn small" href={diff} target="_blank" rel="noopener noreferrer">Diff</a>{/if}
    {#if web}<a class="btn small" href={web} target="_blank" rel="noopener noreferrer">GitHub</a>{/if}
    <span class="pr-meta">{note(pr)}</span>
  </div>
  <div class="pr-actions">
    <button type="button" class="btn ok pr-approve" class:armed={!!armedAt} disabled={!can.approve} onclick={approve}
      onkeydown={e => e.key === "Escape" && armedAt && (e.stopPropagation(), disarm())}>
      {busy ? "Working…" : approveLabel(pr, !!armedAt)}
    </button>
    <button type="button" class="btn" disabled={!can.fix} aria-expanded={fixing} onclick={() => (fixing = !fixing)}>Fix</button>
    <ConfirmButton class="btn bad" ask="Tap again to reject" disabled={!can.reject} onconfirm={() => send("reject")}>Reject</ConfirmButton>
  </div>
  {#if fixing}
    <form class="pr-fix" onsubmit={e => { e.preventDefault(); if (canSendFix(text, busy)) send("fix", text); }}>
      <label for="fix-{pr.project}-{pr.number}">What should be fixed?</label>
      <textarea id="fix-{pr.project}-{pr.number}" rows="3" maxlength="2000" bind:value={text} use:focus
        onkeydown={e => e.key === "Escape" && (e.stopPropagation(), (fixing = false))}></textarea>
      <div class="btn-row">
        <button class="btn ok" disabled={!canSendFix(text, busy)}>Send to fix</button>
        <button type="button" class="btn" onclick={() => (fixing = false)}>Cancel</button>
      </div>
    </form>
  {/if}
</article>
