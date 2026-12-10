<script>
  // A button for actions that are hard to undo: the first click only arms it (the label asks), the second one runs it.
  // It disarms by itself after a few seconds, and a double click never counts as the confirmation.
  import { onDestroy } from "svelte";
  let { onconfirm, ask = "Confirm?", class: cls = "btn", title = "", label = undefined, disabled = false, children } = $props();
  let armed = $state(false), since = 0, timer;
  function disarm() { clearTimeout(timer); armed = false; }
  function click() {
    if (!armed) { armed = true; since = Date.now(); timer = setTimeout(disarm, 5000); return; }
    if (Date.now() - since < 400) return;
    disarm(); onconfirm();
  }
  onDestroy(disarm);
</script>

<button type="button" class={cls} class:armed {title} {disabled} aria-label={armed ? ask : label} onclick={click}
  onkeydown={e => e.key === "Escape" && armed && (e.stopPropagation(), disarm())}>
  {#if armed}{ask}{:else}{@render children()}{/if}
</button>
