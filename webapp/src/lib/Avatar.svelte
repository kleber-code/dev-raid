<script>
  // The sender's profile icon (docs/agent-colors.md, "Profiles"): a picture, else the emoji / symbol / first letter on
  // its colour. A picture that does not load falls back to the text. The ring colour comes from the card's .c-<slot>.
  let { icon = "", url = "" } = $props();
  let failed = $state("");
</script>

<span class="avatar" aria-hidden="true">
  {#if url && failed !== url}<img src={url} alt="" referrerpolicy="no-referrer" loading="lazy" onerror={() => (failed = url)} />
  {:else}{icon}{/if}
</span>
