<script>
  // The message box (always at the bottom): Enter sends to /api/chat, Shift+Enter is a new line. "/" and "@" suggest
  // commands and leaders. Files (attach, paste or drop) are uploaded and sent as "[image] <path>" / "[file] <path>"
  // lines, so agents can open them and the chat shows them. The mic dictates live: the text builds in the box while you talk (server transcription).
  import { untrack } from "svelte";
  import { S, isProject, superOf, label, chat, upload, toast, cancelReply } from "./store.svelte.js";
  import { segmenter, wavB64 } from "./dictation.js";
  import { post } from "./api.js";
  import { sizeText, withNames } from "./files.js";
  import Icon from "./Icon.svelte";
  import Avatar from "./Avatar.svelte";

  let ta = $state(), fileIn = $state();
  let atts = $state([]);                 // {id, name, size, url (blob preview of an image), line?, busy, pct, abort}
  let dragging = $state(false);
  let sending = $state(false), sel = $state(0);

  const COMMANDS = [
    ["/task ", "a task for this project (/task @x … for another)"], ["/worker ", "start a worker now"],
    ["/think ", "a deeper answer (Opus first)"],
    ["/image ", "generate an image: /image a red fox"], ["/done ", "close a task by id"], ["/stop ", "stop a worker"],
    ["/steer ", "correct a worker: /steer w-x text"], ["/wake ", "wake a leader"], ["/sleep ", "put a leader to sleep"],
    ["/allow ", "allow a privileged PC worker"], ["/deny ", "deny a privileged PC worker"],
    ["/redeploy ", "redeploy the app"], ["/log ", "the last deploy log"], ["/night ", "night shift on|off"],
    ["/avatar ", "your icon: a name from the set, or an https image"], ["/help", "every command"],
  ];
  const suggestions = $derived.by(() => {
    const t = S.draft;
    if (/^\/\S*$/.test(t)) return COMMANDS.filter(([c]) => c.startsWith(t.toLowerCase()) && c.trim() !== t).slice(0, 7)
      .map(([c, d]) => ({ text: c, desc: d, replace: t }));
    const m = t.match(/(^|\s)@(\w*)$/);
    const team = S.channel === "_general" ? [{ alias: "all", project: "everyone" }] : [];
    if (m) return [{ alias: "luna", project: "the master" }, ...team, ...S.projects].filter(p => p.alias.startsWith(m[2]))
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
  $effect(() => { S.attaching = atts.length > 0 || sending || listening; });
  $effect(() => {
    if (!S.focusComposer || !ta) return;
    untrack(() => { ta.focus(); ta.setSelectionRange(S.draft.length, S.draft.length); });
  });

  const narrow = matchMedia("(max-width: 759px)").matches;
  const sup = $derived(superOf(S.channel));
  const placeholder = $derived(isProject(S.channel) ? `Message @${label(S.channel)}` + (narrow ? "" : " — / for commands")
    : sup ? (["running", "allowed"].includes(sup.session) ? `Message @${sup.target}`
      : sup.session === "blocked" ? "Tap Approve on the retry above" : `Tell @${sup.target} what to do (starts a 60 min session)`)
    : S.channel === "_general" ? "Message the team room" : narrow ? "A note, or /redeploy @x" : "A note on #deploy, or /redeploy @alias");

  async function send(force = false) {      // force (Ctrl/Cmd+Enter): typed into a busy leader now
    if (sending) return;
    if (atts.some(a => a.busy)) { toast("wait for the file to upload", "error"); return; }
    const lines = atts.filter(a => a.line).map(a => a.line);
    const text = [S.draft.trim(), ...lines].filter(Boolean).join("\n");
    if (!text) return;
    // the box clears at once (waking a leader can take seconds); the text comes back if the server refuses it
    const draft = S.draft, kept = atts, pid = Date.now() + Math.random(), quoted = S.replyTo;
    sending = true; S.draft = ""; atts = []; S.replyTo = null;
    S.pending.push({ id: pid, text, channel: S.channel, reply: quoted });
    const ok = await chat(text, S.channel, "", force, quoted?.id || "");
    S.pending = S.pending.filter(x => x.id !== pid);
    sending = false;
    if (ok) kept.forEach(forget);
    else if (!S.draft && !atts.length) { S.draft = draft; atts = kept; S.replyTo ??= quoted; }
    ta?.focus();
  }

  function onKey(e) {
    if (e.key === "Escape" && S.replyTo && !suggestions.length) { cancelReply(); e.preventDefault(); return; }
    if (suggestions.length) {
      if (e.key === "ArrowDown") { sel = (sel + 1) % suggestions.length; e.preventDefault(); return; }
      if (e.key === "ArrowUp") { sel = (sel - 1 + suggestions.length) % suggestions.length; e.preventDefault(); return; }
      if (e.key === "Tab" || (e.key === "Enter" && !e.shiftKey && S.draft.trim().startsWith("/") && !S.draft.includes(" "))) {
        pick(suggestions[sel]); e.preventDefault(); return;
      }
    }
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(e.ctrlKey || e.metaKey); }
  }

  // ------------------------------------------------------------ files
  let attId = 0;
  const forget = a => { if (a.url) URL.revokeObjectURL(a.url); };
  const update = (id, change) => { atts = atts.map(x => (x.id === id ? { ...x, ...change } : x)); };
  async function addFiles(files) {
    const channel = S.channel;
    await Promise.all([...files].map(async f => {
      const id = ++attId;
      const up = upload(f, channel, pct => update(id, { pct }));
      atts.push({ id, name: f.name || "pasted image", size: f.size, url: f.type.startsWith("image/") ? URL.createObjectURL(f) : "",
        busy: true, pct: 0, abort: up.abort });
      try {
        const r = await up.done;
        update(id, { busy: false, line: r.line });
      } catch (e) {
        if (!e.aborted) toast(`${f.name || "file"}: ${e.message}`, "error");
        atts.filter(x => x.id === id).forEach(forget); atts = atts.filter(x => x.id !== id);
      }
    }));
  }
  function onPaste(e) {
    const files = [...(e.clipboardData?.files || [])];
    if (files.length) { e.preventDefault(); addFiles(files); }
  }
  function onDrop(e) { e.preventDefault(); dragging = false; addFiles(e.dataTransfer.files); }
  function onDragOver(e) { e.preventDefault(); dragging = [...(e.dataTransfer?.types || [])].includes("Files"); }
  function removeAtt(a) { a.abort?.(); forget(a); atts = atts.filter(x => x.id !== a.id); }
  $effect(() => { S.channel; untrack(() => { atts.forEach(a => { a.abort?.(); forget(a); }); atts = []; }); });

  // ------------------------------------------------------------ dictation, live: the text builds while you talk
  // The mic is read as raw audio (16 kHz mono). At every pause (or every 12 s) that piece is sent to /api/transcribe at
  // once and its text goes into the message box, in order. A piece that fails is retried; silence is never sent. The
  // whole recording is kept, so a failed piece never costs the message: "retry" transcribes everything again.
  const SR = !!(navigator.mediaDevices && (window.AudioContext || window.webkitAudioContext));
  let listening = $state(false), busy = $state(false), secs = $state(0), live = $state(""), failedAudio = $state(null);
  let lang = $state(localStorage.getItem("devraid.lang") || "pt-BR");
  let ctx = null, stream = null, proc = null, srcNode = null, timer = null, seg = null, texts = [], pending = 0, base = "";

  function showText() {                                       // what was heard so far, in order, right in the message box
    const heard = texts.filter(t => t && t !== "\u0000").join(" ").replace(/\s+/g, " ").trim();
    S.draft = (base ? base.replace(/\s*$/, " ") : "") + heard;
    live = texts.some(t => t === undefined) ? "…" : "";
  }
  async function transcribePiece(chunks, idx) {
    pending++; texts[idx] = undefined; showText();
    const audio = wavB64(chunks);
    for (let attempt = 0; attempt < 3; attempt++) {
      try {
        const r = await post("transcribe", { audio, lang, fast: true });
        texts[idx] = (r.text || "").trim() || "\u0000"; break;
      } catch (e) {
        if (attempt === 2) { texts[idx] = "\u0000"; failedAudio = seg.all(); toast("a piece was not transcribed — tap ↻ to retry the whole recording", "error"); }
        else await new Promise(res => setTimeout(res, 800 * (attempt + 1)));
      }
    }
    pending--; showText();
    if (!listening && !pending) finish();
  }
  async function toggleMic() {
    if (listening) return stopMic();
    if (busy) return;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, noiseSuppression: true, echoCancellation: true, autoGainControl: true } }); }
    catch (e) {
      const why = { NotAllowedError: "permission denied — allow the microphone for this site", NotFoundError: "no microphone found",
                    NotReadableError: "the microphone is busy in another app" }[e.name] || (e.message || e.name);
      toast("mic: " + why, "error"); return;
    }
    ctx = new (window.AudioContext || window.webkitAudioContext)();
    if (ctx.state === "suspended") await ctx.resume();
    seg = segmenter((chunks, idx) => transcribePiece(chunks, idx)); texts = []; pending = 0; failedAudio = null;
    srcNode = ctx.createMediaStreamSource(stream);
    proc = ctx.createScriptProcessor(4096, 1, 1); proc.onaudioprocess = e => seg.feed(e.inputBuffer.getChannelData(0), ctx.sampleRate);
    srcNode.connect(proc); proc.connect(ctx.destination);
    base = S.draft; listening = true; secs = 0;
    timer = setInterval(() => { secs++; if (secs >= 600) stopMic(); }, 1000);
  }
  function stopMic() {
    if (!listening) return;
    clearInterval(timer);
    try { proc.disconnect(); srcNode.disconnect(); } catch { /* already gone */ }
    stream?.getTracks().forEach(t => t.stop()); ctx?.close();
    seg.end(); listening = false;
    if (pending) busy = true; else finish();
  }
  function finish() {
    busy = false; showText(); live = "";
    if (!texts.some(t => t && t !== "\u0000") && !failedAudio) toast(secs < 1 ? "hold on a bit longer" : "no speech heard", "error");
    ta?.focus();
  }
  async function retryAll() {                                 // the whole recording again, in one piece
    if (!failedAudio) return;
    busy = true;
    try {
      const r = await post("transcribe", { audio: wavB64(failedAudio), lang });
      const t = (r.text || "").trim();
      if (t) { S.draft = (base ? base.replace(/\s*$/, " ") : "") + t; failedAudio = null; } else toast("still nothing heard", "error");
    } catch (e) { toast("transcription: " + e.message, "error"); }
    busy = false; ta?.focus();
  }
  function toggleLang() { lang = lang === "pt-BR" ? "en-US" : "pt-BR"; localStorage.setItem("devraid.lang", lang); }
</script>

<form class="composer" class:dragging onsubmit={e => { e.preventDefault(); send(); }}
  ondragover={onDragOver} ondragleave={e => { if (!e.currentTarget.contains(e.relatedTarget)) dragging = false; }} ondrop={onDrop}>
  {#if suggestions.length}
    <ul class="suggest" role="listbox">
      {#each suggestions as s, i}
        <li role="option" aria-selected={i === sel}><button type="button" class:sel={i === sel} onmousedown={e => { e.preventDefault(); pick(s); }}>
          <span class="s-text">{s.text}</span><span class="s-desc">{s.desc}</span></button></li>
      {/each}
    </ul>
  {/if}
  {#if S.replyTo}
    <div class="quote-bar c-{S.replyTo.color}">
      <Avatar name={S.replyTo.from} icon={S.replyTo.icon} initial={S.replyTo.initial} url={S.replyTo.image_url} color={S.replyTo.color} featured={S.replyTo.featured} />
      <span class="quote-info"><span class="quote-who">Replying to {S.replyTo.from}</span><span class="quote-text">{S.replyTo.excerpt}</span></span>
      <button type="button" class="icon-btn small" aria-label="Cancel reply" title="Cancel reply (Esc)" onclick={cancelReply}><Icon name="x" size={14} /></button>
    </div>
  {/if}
  {#if atts.length}
    <div class="atts">
      {#each atts as a (a.id)}
        <div class="att" class:busy={a.busy}>
          {#if a.url}<img src={a.url} alt="" />{:else}<span class="att-icon"><Icon name="file" /></span>{/if}
          <span class="att-info"><span class="att-name">{a.name}</span>
            <span class="att-meta">{a.busy ? `uploading ${a.pct}%` : sizeText(a.size)}</span>
            {#if a.busy}<progress max="100" value={a.pct} aria-label="Uploading {a.name}"></progress>{/if}</span>
          <button type="button" class="icon-btn small" aria-label="Remove {a.name}" onclick={() => removeAtt(a)}><Icon name="x" size={14} /></button>
        </div>
      {/each}
    </div>
  {/if}
  <div class="composer-row">
    <textarea bind:this={ta} bind:value={S.draft} rows="2" {placeholder} aria-label="Message"
      onkeydown={onKey} onpaste={onPaste} enterkeyhint="send"></textarea>
    <span class="composer-gap"></span>
    <button type="button" class="icon-btn" title="Attach files (or paste, or drop them here)" aria-label="Attach files" onclick={() => fileIn.click()}><Icon name="clip" /></button>
    <input bind:this={fileIn} type="file" multiple hidden onchange={e => { addFiles([...e.target.files]); e.target.value = ""; }} />
    {#if SR}
      <button type="button" class="lang-btn" title="Dictation language" onclick={toggleLang}>{lang === "pt-BR" ? "PT" : "EN"}</button>
      {#if failedAudio && !listening}
        <button type="button" class="icon-btn" title="Transcribe the whole recording again" aria-label="Retry transcription" disabled={busy} onclick={retryAll}>↻</button>
      {/if}
      <button type="button" class="icon-btn mic" class:on={listening} class:busy disabled={busy && !listening}
        title={busy ? "Finishing the transcription…" : listening ? `Recording ${secs}s — tap to stop` : "Dictate (the text appears while you talk)"}
        aria-label="Dictate" aria-pressed={listening} onclick={toggleMic}>{#if listening}<span class="rec-secs">{secs}s{live}</span>{:else if busy}…{:else}<Icon name="mic" />{/if}</button>
    {/if}
    <button type="submit" class="send-btn" disabled={sending || (!S.draft.trim() && !atts.some(a => a.line))} aria-label="Send" title="Enter sends · Ctrl+Enter sends now, even if the leader is busy"><Icon name="send" /></button>
  </div>
  {#if S.channel === "_general"}<p class="composer-hint">No @ = Luna only · @name = that agent · @all = everyone</p>{/if}
</form>
