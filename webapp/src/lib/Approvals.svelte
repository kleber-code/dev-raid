<script>
  // A banner while something waits for you: tasks for @root/@home (/api/approvals/decide), agents' approval requests
  // (/api/approve) and leaders asking for a privileged worker on your PC (/allow @alias or /deny @alias).
  import { S, approve, decideSuper, answerPrivilege } from "./store.svelte.js";
  import { shortTask } from "./shorttask.js";
  import Icon from "./Icon.svelte";
  import ConfirmButton from "./ConfirmButton.svelte";

  const wide = !matchMedia("(max-width: 759px)").matches;
  let picked = $state(null);                 // what you chose; before that: folded on a phone, unless a @root task waits
  const open = $derived(picked ?? (wide || S.superRequests.length > 0 || S.requests.length > 0 || location.hash === "#approvals"));
  const n = $derived(S.requests.length + S.superRequests.length + S.privileges.length);
</script>

{#if n}
  <section class="approvals" aria-label="Waiting for you">
    <button class="ap-head" onclick={() => (picked = !open)} aria-expanded={open}>
      <Icon name="alert" size={18} />
      <span>{n} {n > 1 ? "things wait" : "thing waits"} for you</span>
      <span class="ap-chev" class:open><Icon name="down" size={16} /></span>
    </button>
    {#if open}
      <div class="ap-list">
        {#each S.superRequests as r (r.id)}
          <div class="ap-item">
            <div class="ap-body">
              <div class="ap-what"><b>@{r.target}</b>{" · "}{r.by} asks{" · "}{r.kind === "followup" ? `new task for the running session (${r.minutes} min left)` : `start a session, ${r.minutes} min`}</div>
              <pre class="ap-detail">{r.task}{#if r.why}{"\n"}why: {r.why}{/if}</pre>
            </div>
            <div class="ap-btns">
              <button class="btn bad" onclick={() => decideSuper(r.id, false)}>Decline</button>
              <ConfirmButton class="btn ok" ask="Tap again to approve" onconfirm={() => decideSuper(r.id, true)}>Approve</ConfirmButton>
            </div>
          </div>
        {/each}
        {#each S.requests as r (r.id)}
          <div class="ap-item">
            <div class="ap-body">
              <div class="ap-what"><b>{r.project}</b>{" · "}{r.who || r.agent || "an agent"}{" "}{r.kind === "secret" ? "wants to use a saved password (one tap: it then works for 1 hour)" : `asks: ${r.tool || r.kind}`}</div>
              {#if r.detail}<pre class="ap-detail">{typeof r.detail === "string" ? r.detail : JSON.stringify(r.detail, null, 1)}</pre>{/if}
            </div>
            <div class="ap-btns">
              <button class="btn bad" onclick={() => approve(r.id, false)}>Deny</button>
              <ConfirmButton class="btn ok" ask="Tap again to approve" onconfirm={() => approve(r.id, true)}>Approve</ConfirmButton>
            </div>
          </div>
        {/each}
        {#each S.privileges as r (r.id)}
          <div class="ap-item">
            <div class="ap-body">
              <div class="ap-what"><b>@{r.alias}</b> asks for a privileged worker on your PC</div>
              <pre class="ap-detail">{#if r.why}why: {r.why}{"\n"}{/if}task: {shortTask(r.task)}{#if r.folder}{"\n"}folder: {r.folder}{/if}</pre>
              {#if shortTask(r.task) !== r.task}<details><summary>Full task</summary><pre class="ap-detail">{r.task}</pre></details>{/if}
            </div>
            <div class="ap-btns">
              <button class="btn bad" onclick={() => answerPrivilege(r, false)}>Deny</button>
              <ConfirmButton class="btn ok" ask="Tap again to allow" onconfirm={() => answerPrivilege(r, true)}>{r.trust_hours ? `Allow (trusts it for ${r.trust_hours} h)` : "Allow"}</ConfirmButton>
            </div>
          </div>
        {/each}
      </div>
    {/if}
  </section>
{/if}
