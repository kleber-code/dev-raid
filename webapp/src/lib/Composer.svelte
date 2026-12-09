<script>
  // The message box (always at the bottom): Enter sends to /api/chat, Shift+Enter is a new line. "/" and "@" suggest
  // commands and leaders. Images (attach or paste) are uploaded into the project and sent as "[image] <path>" lines,
  // so the leader can open them. The mic dictates (Web Speech API; hidden where the browser has none).
  import { untrack } from "svelte";
  import { S, isProject, label, chat, upload, toast } from "./store.svelte.js";
  import { post } from "./api.js";
  import Icon from "./Icon.svelte";

  let ta = $state(), fileIn = $state();
  let atts = $state([]);                 // {id, name, url (blob preview), path?, abs?, error?, busy}
  let sending = $state(false), sel = $state(0);

  const COMMANDS = [
    ["/task ", "a task for this project (/task @x … for another)"], ["/worker ", "start a worker now"],
    ["/think ", "a deeper answer (Opus first)"], ["/done ", "close a task by id"], ["/stop ", "stop a worker"],
    ["/steer ", "correct a worker: /steer w-x text"], ["/wake ", "wake a leader"], ["/sleep ", "put a leader to sleep"],
    ["/allow ", "allow a privileged PC worker"], ["/deny ", "deny a privileged PC worker"],
    ["/redeploy ", "redeploy the app"], ["/log ", "the last deploy log"], ["/night ", "night shift on|off"], ["/help", "every command"],
  ];
  const suggestions = $derived.by(() => {
    const t = S.draft;
    if (/^\/\S*$/.test(t)) return COMMANDS.filter(([c]) => c.startsWith(t.toLowerCase()) && c.trim() !== t).slice(0, 7)
      .map(([c, d]) => ({ text: c, desc: d, replace: t }));
    const m = t.match(/(^|\s)@(\w*)$/);
    if (m) return [{ alias: "luna", project: "the master" }, ...S.projects].filter(p => p.alias.startsWith(m[2]))
      .slice(0, 7).map(p => ({ text: "@" + p.alias + " ", desc: p.project, replace: "@" + m[2] }));
    return [];
  });
  $effect(() => { suggestions; sel = 0; });

  function pick(s) {
    S.draft = S.draft.slice(0, S.draft.length - s.replace.length) + s.text;
    ta?.focus(); grow();
  }

  function grow() {
    if (!ta) return;
    ta.style.height = "auto";                                 // CSSOM (allowed by the CSP, unlike style="")
    ta.style.height = Math.min(ta.scrollHeight, 220) + "px";
  }
  $effect(() => { S.draft; queueMicrotask(grow); });
  $effect(() => {
    if (!S.focusComposer || !ta) return;
    untrack(() => { ta.focus(); ta.setSelectionRange(S.draft.length, S.draft.length); });
  });

  const narrow = matchMedia("(max-width: 759px)").matches;
  const placeholder = $derived(isProject(S.channel) ? `Message @${label(S.channel)}` + (narrow ? "" : " — / for commands")
    : S.channel === "_root" || S.channel === "_home" ? `Tell @${S.channel.slice(1)} what to do (starts a 60 min session)`
    : S.channel === "_general" ? "Message Luna" + (narrow ? "" : " — @alias wakes a leader") : narrow ? "A note, or /redeploy @x" : "A note on #deploy, or /redeploy @alias");

  async function send() {
    if (sending) return;
    if (atts.some(a => a.busy)) { toast("wait for the image to upload", "error"); return; }
    const imgs = atts.filter(a => a.abs).map(a => `[image] ${a.abs}`);
    const text = [S.draft.trim(), ...imgs].filter(Boolean).join("\n");
    if (!text) return;
    // the box clears at once (waking a leader can take seconds); the text comes back if the server refuses it
    const draft = S.draft, kept = atts, pid = Date.now() + Math.random();
    sending = true; S.draft = ""; atts = [];
    S.pending.push({ id: pid, text, channel: S.channel });
    const ok = await chat(text);
    S.pending = S.pending.filter(x => x.id !== pid);
    sending = false;
    if (ok) kept.forEach(a => URL.revokeObjectURL(a.url));
    else if (!S.draft && !atts.length) { S.draft = draft; atts = kept; }
    ta?.focus();
  }

  function onKey(e) {
    if (suggestions.length) {
      if (e.key === "ArrowDown") { sel = (sel + 1) % suggestions.length; e.preventDefault(); return; }
      if (e.key === "ArrowUp") { sel = (sel - 1 + suggestions.length) % suggestions.length; e.preventDefault(); return; }
      if (e.key === "Tab" || (e.key === "Enter" && !e.shiftKey && S.draft.trim().startsWith("/") && !S.draft.includes(" "))) {
        pick(suggestions[sel]); e.preventDefault(); return;
      }
    }
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
  }

  // ------------------------------------------------------------ images
  let attId = 0;
  async function addFiles(files) {
    if (!isProject(S.channel)) { toast("images go to a project channel", "error"); return; }
    const project = S.channel;
    for (const f of files) {
      if (!f.type.startsWith("image/")) continue;
      const a = { id: ++attId, name: f.name || "pasted image", url: URL.createObjectURL(f), busy: true };
      atts.push(a);
      try {
        const r = await upload(f, project);
        atts = atts.map(x => (x.id === a.id ? { ...x, busy: false, path: r.path, abs: r.abs } : x));
      } catch (e) {
        toast(e.message, "error");
        URL.revokeObjectURL(a.url); atts = atts.filter(x => x.id !== a.id);
      }
    }
  }
  function onPaste(e) {
    const files = [...(e.clipboardData?.files || [])].filter(f => f.type.startsWith("image/"));
    if (files.length) { e.preventDefault(); addFiles(files); }
  }
  function removeAtt(a) { URL.revokeObjectURL(a.url); atts = atts.filter(x => x.id !== a.id); }
  $effect(() => { S.channel; untrack(() => { atts.forEach(a => URL.revokeObjectURL(a.url)); atts = []; }); });

  // ------------------------------------------------------------ dictation: record here, transcribe on the server
  // (the browser's own speech recognition was poor): MediaRecorder -> 16 kHz mono WAV -> /api/transcribe
  const SR = !!(navigator.mediaDevices && window.MediaRecorder);
  let rec = null, chunks = [], stream = null, listening = $state(false), busy = $state(false), secs = $state(0), timer = null;
  let lang = $state(localStorage.getItem("devraid.lang") || "pt-BR");
  async function toggleMic() {
    if (busy) return;
    if (listening) { rec?.stop(); return; }
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, noiseSuppression: true, echoCancellation: true } }); }
    catch (e) { toast("mic: " + (e.message || e.name), "error"); return; }
    chunks = []; rec = new MediaRecorder(stream);
    rec.ondataavailable = e => { if (e.data.size) chunks.push(e.data); };
    rec.onstop = async () => {
      listening = false; clearInterval(timer); stream.getTracks().forEach(t => t.stop());
      if (secs < 1) { toast("hold on a bit longer", "error"); return; }
      busy = true;
      try {
        const wav = await toWav16k(new Blob(chunks, { type: rec.mimeType }));
        const r = await post("transcribe", { audio: wav, lang });
        const t = (r.text || "").trim();
        if (t) S.draft = (S.draft ? S.draft.replace(/\s*$/, " ") : "") + t; else toast("no speech heard", "error");
      } catch (e) { toast("transcription: " + e.message, "error"); }
      busy = false; ta?.focus();
    };
    rec.start(250); listening = true; secs = 0; timer = setInterval(() => { secs++; if (secs >= 300) rec.stop(); }, 1000);
  }
  async function toWav16k(blob) {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const src = await ctx.decodeAudioData(await blob.arrayBuffer()); ctx.close();
    const rate = 16000, len = Math.ceil(src.duration * rate);
    const off = new OfflineAudioContext(1, len, rate); const node = off.createBufferSource();
    node.buffer = src; node.connect(off.destination); node.start();
    const pcm = (await off.startRendering()).getChannelData(0);
    const buf = new ArrayBuffer(44 + pcm.length * 2), v = new DataView(buf);
    const w = (o, s) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
    w(0, "RIFF"); v.setUint32(4, 36 + pcm.length * 2, true); w(8, "WAVE"); w(12, "fmt "); v.setUint32(16, 16, true);
    v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true);
    v.setUint16(32, 2, true); v.setUint16(34, 16, true); w(36, "data"); v.setUint32(40, pcm.length * 2, true);
    for (let i = 0; i < pcm.length; i++) { const x = Math.max(-1, Math.min(1, pcm[i])); v.setInt16(44 + i * 2, x < 0 ? x * 0x8000 : x * 0x7fff, true); }
    let bin = ""; const bytes = new Uint8Array(buf);
    for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    return btoa(bin);
  }
  function toggleLang() { lang = lang === "pt-BR" ? "en-US" : "pt-BR"; localStorage.setItem("devraid.lang", lang); }
</script>

<form class="composer" onsubmit={e => { e.preventDefault(); send(); }}
  ondragover={e => e.preventDefault()} ondrop={e => { e.preventDefault(); addFiles([...e.dataTransfer.files]); }}>
  {#if suggestions.length}
    <ul class="suggest" role="listbox">
      {#each suggestions as s, i}
        <li role="option" aria-selected={i === sel}><button type="button" class:sel={i === sel} onmousedown={e => { e.preventDefault(); pick(s); }}>
          <span class="s-text">{s.text}</span><span class="s-desc">{s.desc}</span></button></li>
      {/each}
    </ul>
  {/if}
  {#if atts.length}
    <div class="atts">
      {#each atts as a (a.id)}
        <div class="att" class:busy={a.busy}>
          <img src={a.url} alt="" />
          <span class="att-name">{a.busy ? "uploading…" : a.name}</span>
          <button type="button" class="icon-btn small" aria-label="Remove image" onclick={() => removeAtt(a)}><Icon name="x" size={14} /></button>
        </div>
      {/each}
    </div>
  {/if}
  <div class="composer-row">
    {#if isProject(S.channel)}
      <button type="button" class="icon-btn" title="Attach an image (or paste one)" aria-label="Attach an image" onclick={() => fileIn.click()}><Icon name="clip" /></button>
      <input bind:this={fileIn} type="file" accept="image/png,image/jpeg,image/webp,image/gif" multiple hidden
        onchange={e => { addFiles([...e.target.files]); e.target.value = ""; }} />
    {/if}
    <textarea bind:this={ta} bind:value={S.draft} rows="1" {placeholder} aria-label="Message"
      onkeydown={onKey} onpaste={onPaste} enterkeyhint="send"></textarea>
    {#if SR}
      <button type="button" class="lang-btn" title="Dictation language" onclick={toggleLang}>{lang === "pt-BR" ? "PT" : "EN"}</button>
      <button type="button" class="icon-btn mic" class:on={listening} class:busy disabled={busy}
        title={busy ? "Transcribing…" : listening ? `Recording ${secs}s — tap to stop` : "Dictate"}
        aria-label="Dictate" aria-pressed={listening} onclick={toggleMic}>{#if listening}<span class="rec-secs">{secs}s</span>{:else if busy}…{:else}<Icon name="mic" />{/if}</button>
    {/if}
    <button type="submit" class="send-btn" disabled={sending || (!S.draft.trim() && !atts.some(a => a.abs))} aria-label="Send"><Icon name="send" /></button>
  </div>
</form>
