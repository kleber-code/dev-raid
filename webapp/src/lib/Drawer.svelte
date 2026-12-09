<script>
  let { title, onclose, children } = $props();
</script>
<div class="scrim" onclick={onclose} role="presentation"></div>
<aside class="drawer" aria-label={title}>
  <header><h2>{title}</h2><button class="icon" onclick={onclose} aria-label="Close">✕</button></header>
  <div class="body">{@render children()}</div>
</aside>
<style>
  .scrim { position: fixed; inset: 0; z-index: 30; background: rgba(0,0,0,.45); }
  .drawer { position: fixed; z-index: 31; top: 0; right: 0; bottom: 0; width: min(480px, 100vw); display: flex; flex-direction: column;
    background: var(--panel); border-left: 1px solid var(--line); box-shadow: -12px 0 40px rgba(0,0,0,.4); animation: in .16s ease-out; }
  header { display: flex; align-items: center; gap: 8px; padding: 10px 12px 10px 18px; border-bottom: 1px solid var(--line); }
  h2 { flex: 1; margin: 0; font-size: 17px; }
  .body { flex: 1; overflow: auto; padding: 14px 16px calc(16px + env(safe-area-inset-bottom)); }
  @keyframes in { from { transform: translateX(30px); opacity: 0; } }
  @media (max-width: 760px) {
    .drawer { top: auto; left: 0; width: 100vw; height: 86dvh; border-left: 0; border-radius: 18px 18px 0 0; animation-name: up; }
    @keyframes up { from { transform: translateY(40px); opacity: 0; } }
  }
</style>
