<script>
  // An agent's face (docs/agent-colors.md, "Profiles"): a picture, else its icon from the set in its colour on a tint,
  // else its initial. A picture that does not load falls back to the icon. Square with corner brackets, as in the
  // launcher. `featured` (Luna): bigger and
  // a star. `status`: the leader's state dot on the corner.
  import { AGENT_ICONS } from "./agenticons.js";
  import { face } from "./avatar.js";

  let { name = "", icon = "", initial = "", url = "", color = "", featured = false, status = "", size = "md" } = $props();
  let failed = $state("");
  const f = $derived(face({ name, icon, initial, url }, AGENT_ICONS, failed));
</script>

<span class="avatar av-{size} {color ? `c-${color}` : ''}" class:featured aria-hidden="true">
  <span class="face">
    {#if f.kind === "image"}<img src={f.value} alt="" referrerpolicy="no-referrer" loading="lazy" onerror={() => (failed = url)} />
    {:else if f.kind === "icon"}
      <!-- eslint-disable-next-line svelte/no-at-html-tags : our own generated drawings, never data from the server -->
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{@html f.value}</svg>
    {:else}{f.value}{/if}
  </span>
  {#if featured}
    <span class="star"><svg viewBox="0 0 24 24" fill="currentColor"><path d="M12 2.5l2.9 6 6.6.9-4.8 4.6 1.2 6.5-5.9-3.2-5.9 3.2 1.2-6.5-4.8-4.6 6.6-.9z" /></svg></span>
  {/if}
  {#if status}<span class="dot {status}"></span>{/if}
</span>
