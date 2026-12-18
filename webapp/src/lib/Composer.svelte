<script>
  // The message box (always at the bottom): Enter sends to /api/chat, Shift+Enter is a new line. "/" and "@" suggest
  // commands and leaders. Files (attach, paste or drop) are uploaded and sent as "[image] <path>" / "[file] <path>"
  // lines, so agents can open them and the chat shows them. The mic dictates live: the text builds in the box while you talk (server transcription).
  // Send during a dictation waits for the last words.
  import { onDestroy, untrack } from "svelte";
  import { S, isProject, superOf, label, chat, upload, toast, cancelReply } from "./store.svelte.js";
  import { dictation, wavB64 } from "./dictation.js";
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
  $effect(() => { S.attaching = atts.length > 0 || sending || listening || busy; });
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
    if (sending || queued) return;
    if (atts.some(a => a.busy)) { toast("wait for the file to upload", "error"); return; }
    if (listening || busy) return sendWhenHeard(force);      // the last words are still on their way: wait for them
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
    if (e.key === "Escape" && queued) { queued = null; e.preventDefault(); return; }   // not sent; the text stays here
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
  // Send while recording (or while the last words are being written) stops the mic and waits: the message goes out once,
  // complete. At the end the whole text is cleaned once (/api/polish). If a piece could not be transcribed it does not go out; the text stays in the box.
  const SR = !!(navigator.mediaDevices && (window.AudioContext || window.webkitAudioContext));
  const POLISH_MS = 12000;               // a message never waits longer than this for its clean version
  const TAIL_MS = 300;                   // the mic stays open this long after "stop": people tap on their last word
  let listening = $state(false), busy = $state(false), secs = $state(0), live = $state(""), failedAudio = $state(null);
  let queued = $state(null);             // a message waiting for its last words: {force, channel, lines, reply, left}
  let lang = $state(localStorage.getItem("devraid.lang") || "pt-BR");
  let mic = null, dict = null, base = "", opening = false;      // mic: what is open right now, to close it

  const joined = heard => (base && heard ? base.replace(/\s*$/, " ") : base) + heard;
  async function toggleMic() {
    if (listening) return stopMic();
    if (busy || opening) return;
    const channel = S.channel; let stream; opening = true;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, noiseSuppression: true, echoCancellation: true, autoGainControl: true } }); }
    catch (e) {
      const why = { NotAllowedError: "permission denied — allow the microphone for this site", NotFoundError: "no microphone found",
                    NotReadableError: "the microphone is busy in another app" }[e.name] || (e.message || e.name);
      toast("mic: " + why, "error"); return;
    } finally { opening = false; }
    if (channel !== S.channel) { stream.getTracks().forEach(t => t.stop()); return; }
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    if (ctx.state === "suspended") ctx.resume();
    base = S.draft; failedAudio = null; queued = null; secs = 0; live = "";
    const speech = lang;
    const d = dict = dictation(async chunks => (await post("transcribe", { audio: wavB64(chunks), lang: speech })).text, {
      onText: (heard, waiting) => { if (S.channel === channel) S.draft = joined(heard); live = waiting ? "…" : ""; },
      onDone: (heard, failed) => finish(d, heard, failed, speech),
    });
    const rate = ctx.sampleRate;
    const srcNode = ctx.createMediaStreamSource(stream), proc = ctx.createScriptProcessor(4096, 1, 1);
    proc.onaudioprocess = e => d.feed(e.inputBuffer.getChannelData(0), rate);
    srcNode.connect(proc); proc.connect(ctx.destination);
    listening = true;
    mic = { ctx, stream, srcNode, proc, timer: setInterval(() => { secs++; if (secs >= 600) stopMic(); }, 1000) };
  }
  function closeMic(m) {
    clearInterval(m.timer);
    try { m.proc.disconnect(); m.srcNode.disconnect(); } catch { /* already gone */ }
    m.stream.getTracks().forEach(t => t.stop()); m.ctx.close().catch(() => {});
  }
  function stopMic() {
    if (!listening) return;
    listening = false; busy = true;
    const m = mic, d = dict; clearInterval(m.timer);
    setTimeout(() => { closeMic(m); d.end(); }, TAIL_MS);
  }
  function sendWhenHeard(force) {
    queued = { force, channel: S.channel, lines: atts.filter(a => a.line).map(a => a.line), reply: S.replyTo?.id || "", left: false };
    stopMic();
  }
  // The complete dictation -> one clear message (no "um", no repeats). Never in the way: slow or failed = the raw words.
  async function clean(heard, speech) {
    const raw = new Promise(done => setTimeout(() => done(heard), POLISH_MS));
    return Promise.race([raw, post("polish", { text: heard, lang: speech }).then(r => r.text || heard, () => heard)]);
  }
  async function finish(d, heard, failed, speech) {
    if (heard && !failed) {
      const shown = S.draft; live = "…";
      const text = await clean(heard, speech);
      if (d !== dict) return;                                 // dropped meanwhile (another channel)
      if (S.draft === shown && shown === joined(heard)) S.draft = joined(text);   // never over something typed since
      heard = text;
    }
    const q = queued; queued = null; busy = false; live = "";
    if (failed) {
      if (q?.left) { toast(`the message to ${label(q.channel)} was not sent: a part was not transcribed`, "error"); return; }
      failedAudio = d.all();
      toast((q ? "not sent: " : "") + "a piece was not transcribed — tap ↻ to retry the whole recording", "error");
    } else if (q) {
      if (!q.left) { if (!S.draft.trim() && !atts.length) toast("no speech heard", "error"); return send(q.force); }
      const text = [joined(heard).trim(), ...q.lines].filter(Boolean).join("\n");   // another channel is open by now
      if (text) await chat(text, q.channel, "", q.force, q.reply);
      return;
    } else if (!heard) toast(secs < 1 ? "hold on a bit longer" : "no speech heard", "error");
    ta?.focus();
  }
  // another channel: a recording that was not sent is dropped with its draft; one that was sent still goes to its channel
  $effect(() => { S.channel; untrack(() => {
    failedAudio = null;
    if (queued) { queued.left = true; return; }
    if (!(listening || busy)) return;
    dict?.cancel(); dict = null;
    if (listening) closeMic(mic);
    listening = busy = false; live = "";
  }); });
  // another page: the mic never stays open behind it; what was said still lands in the draft (or goes out, if sent)
  onDestroy(() => { if (queued) queued.left = true; else stopMic(); });
  async function retryAll() {                                 // the whole recording again, in one piece
    if (!failedAudio || busy) return;
    const audio = failedAudio, channel = S.channel, speech = lang; busy = true;
    let t = "";
    try { t = ((await post("transcribe", { audio: wavB64(audio), lang: speech })).text || "").trim(); }
    catch { /* finish() says it */ }
    if (S.channel !== channel && !queued) return;
    if (t) { failedAudio = null; if (S.channel === channel) S.draft = joined(t); }
    finish(dict = { all: () => audio, cancel() {} }, t, !t, speech);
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
    <textarea bind:this={ta} bind:value={S.draft} rows="2" {placeholder} readonly={listening || busy} aria-label="Message"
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
    <button type="submit" class="send-btn" class:waiting={!!queued} disabled={sending || !!queued || (!listening && !busy && !S.draft.trim() && !atts.some(a => a.line))} aria-label="Send" title={queued ? "Sending when the last words are written (Esc cancels)" : listening ? "Stop and send the complete text" : "Enter sends · Ctrl+Enter sends now, even if the leader is busy"}>{#if queued}…{:else}<Icon name="send" />{/if}</button>
  </div>
  {#if S.channel === "_general"}<p class="composer-hint">No @ = Luna only · @name = that agent · @all = everyone</p>{/if}
</form>
