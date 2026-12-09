<script>
  // The message box (always at the bottom): Enter sends to /api/chat, Shift+Enter is a new line. "/" and "@" suggest
  // commands and leaders. Images (attach or paste) are uploaded into the project and sent as "[image] <path>" lines,
  // so the leader can open them. The mic dictates (Web Speech API; hidden where the browser has none).
  import { untrack } from "svelte";
  import { S, isProject, label, chat, upload, toast } from "./store.svelte.js";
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
    if (m) return [{ alias: "suna", project: "the master" }, ...S.projects].filter(p => p.alias.startsWith(m[2]))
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
    : S.channel === "_general" ? "Message Suna" + (narrow ? "" : " — @alias wakes a leader") : narrow ? "A note, or /redeploy @x" : "A note on #deploy, or /redeploy @alias");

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

  // ------------------------------------------------------------ dictation
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  let rec = null, listening = $state(false), lang = $state(localStorage.getItem("devraid.lang") || "pt-BR");
  let before = "";
  function toggleMic() {
    if (listening) { rec?.stop(); return; }
    rec = new SR(); rec.lang = lang; rec.continuous = true; rec.interimResults = true;
    before = S.draft ? S.draft.replace(/\s*$/, " ") : "";
    rec.onresult = e => {
      let text = "";
      for (let i = 0; i < e.results.length; i++) text += e.results[i][0].transcript;
      S.draft = before + text.trimStart();
    };
    rec.onerror = e => { if (e.error !== "aborted" && e.error !== "no-speech") toast("mic: " + e.error, "error"); };
    rec.onend = () => { listening = false; ta?.focus(); };
    try { rec.start(); listening = true; } catch (e) { toast("mic: " + e.message, "error"); }
  }
  function toggleLang() {
    lang = lang === "pt-BR" ? "en-US" : "pt-BR"; localStorage.setItem("devraid.lang", lang);
    if (listening) { rec?.stop(); }
  }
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
      <button type="button" class="icon-btn mic" class:on={listening} title={listening ? "Stop dictation" : "Dictate"}
        aria-label="Dictate" aria-pressed={listening} onclick={toggleMic}><Icon name="mic" /></button>
    {/if}
    <button type="submit" class="send-btn" disabled={sending || (!S.draft.trim() && !atts.some(a => a.abs))} aria-label="Send"><Icon name="send" /></button>
  </div>
</form>
