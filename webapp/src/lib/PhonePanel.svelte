<script>
  // "Connect a phone": a one-time pairing code for the launcher, and the paired phones (docs/phone-api.md).
  // While a code is open the list is read every 5 s, so the new phone shows up by itself.
  import { onDestroy, onMount } from "svelte";
  import { S, toast } from "./store.svelte.js";
  import { get, post } from "./api.js";
  import { TTL_MIN, countdown, when, newDevice } from "./phone.js";
  import Icon from "./Icon.svelte";
  import ConfirmButton from "./ConfirmButton.svelte";

  let name = $state("Launcher"), busy = $state(false), now = $state(Date.now());
  let code = $state(null);          // {code, deadline, known}: the open code; the deadline is on this clock
  let devices = $state(null), error = $state(""), connected = $state("");
  let tick = 0, poll;

  const expired = $derived(!!code && now >= code.deadline);

  async function load() {
    try {
      devices = (await get("phone/devices")).devices; error = "";
      const added = code && newDevice(code.known, devices);
      if (added) { connected = added.name; stop(); }
    } catch (e) { error = e.message; }
  }
  function stop() { clearInterval(poll); clearInterval(tick); code = null; }

  async function make(e) {
    e.preventDefault();
    if (busy) return;
    busy = true;
    try {
      await load();
      if (!devices) throw new Error(error);
      const known = devices.map(d => d.id), start = Date.now();
      const r = await post("phone/pair", { name, ttl_min: TTL_MIN });
      stop(); connected = ""; now = Date.now();
      code = { code: r.code, deadline: start + TTL_MIN * 60000, known };
      tick = setInterval(() => { now = Date.now(); if (now >= code.deadline) { clearInterval(tick); clearInterval(poll); load(); } }, 1000);
      poll = setInterval(load, 5000);
    } catch (e) { toast(e.message, "error"); }
    busy = false;
  }

  async function copy() {
    try { await navigator.clipboard.writeText(code.code); toast("code copied"); }
    catch { toast("could not copy: type the code", "error"); }
  }

  async function revoke(d) {
    try { await post("phone/devices/revoke", { id: d.id }); toast(`${d.name} revoked`); }
    catch (e) { toast(e.message, "error"); }
    await load();
  }

  onMount(load);
  onDestroy(stop);
</script>

<div class="overlay" role="presentation" onclick={e => e.target === e.currentTarget && (S.phone = false)}>
  <div class="sheet phone-sheet" role="dialog" aria-label="Connect a phone">
    <header class="sheet-head"><h2>Connect a phone</h2>
      <button class="icon-btn" aria-label="Close" onclick={() => (S.phone = false)}><Icon name="x" /></button></header>
    <div class="phone-body">
      <form class="phone-form" onsubmit={make}>
        <label>Name<input bind:value={name} maxlength="60" autocomplete="off" placeholder="Launcher" /></label>
        <button class="btn ok" disabled={busy}>{code ? "New code" : "Make code"}</button>
      </form>
      <p class="phone-help">Type this code in the launcher (Luna Settings -> Connect dev raid). One use, {TTL_MIN} minutes.</p>

      <div aria-live="polite">
        {#if code && !expired}
          <div class="phone-code">
            <output>{code.code}</output>
            <p>Expires in <b role="timer" aria-live="off">{countdown(code.deadline, now)}</b></p>
            <button class="btn" onclick={copy}>Copy code</button>
          </div>
        {:else if expired}
          <p class="phone-note">The code expired. Make a new one.</p>
        {:else if connected}
          <p class="phone-note ok"><Icon name="check" size={18} /> {connected} is connected.</p>
        {/if}
      </div>

      <h3 class="phone-title">Phones</h3>
      {#if error}<p class="phone-note" role="alert">Could not read the phones: {error}</p>{/if}
      {#if devices?.length}
        <ul class="phone-list">
          {#each devices as d (d.id)}
            <li>
              <div class="phone-info">
                <b>{d.name}</b> <span>{d.device}</span>
                <small>Paired {when(d.created)} · Last used {when(d.last_used)}</small>
              </div>
              <ConfirmButton class="btn bad small" ask="Revoke?" label={`Revoke ${d.name}`} onconfirm={() => revoke(d)}>Revoke</ConfirmButton>
            </li>
          {/each}
        </ul>
      {:else if devices}
        <p class="phone-note">No phone connected</p>
      {:else if !error}
        <p class="phone-note">Loading…</p>
      {/if}
    </div>
  </div>
</div>
