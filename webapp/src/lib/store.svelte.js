// The app's state and everything that talks to the server: the project list (/api/overview), the open channel's
// conversation (/api/feed, fetched incrementally with ?since=), its activity (/api/activity), the leader working live
// (/api/live, its transcript, fetched incrementally by byte offset), chat, interrupt, approvals, uploads.
import { buildOf, freshStep } from "./fresh.js";
import { base, get, post } from "./api.js";
import { MAX_UPLOAD } from "./files.js";
import { findCard, keyOf, moveLocal, todayStart } from "./kanban.js";

export const GENERAL = "_general", DEPLOY = "_deploy";
const KEY = "devraid.";
const load = (k, d) => { try { const v = JSON.parse(localStorage.getItem(KEY + k)); return v ?? d; } catch { return d; } };
const save = (k, v) => { try { localStorage.setItem(KEY + k, JSON.stringify(v)); } catch { /* private mode */ } };

export const S = $state({
  projects: [], luna: null, supers: [], requests: [], superRequests: [], privileges: [], trust: [], loaded: false,
  channel: load("channel", GENERAL),
  cards: [], feedLoading: true,
  activity: null,
  term: null,                       // {project, pane, name} of the open live terminal
  palette: false,
  heavy: null,                      // {slots, running, waiting, note}: the machine's heavy jobs
  heavyOpen: false,
  usage: null,                      // {claude, codex, top, tokens24h}: plan use and reset times
  modelsOpen: false,
  envs: null,                       // project of the open "Secrets and envs" panel
  phone: false,                     // the "Connect a phone" panel
  view: "chat",                     // phone drill-down: list | chat | activity
  drawer: false,                    // medium screens: the activity drawer
  toasts: [],
  sheet: null,                      // {title, text}: a long command result (/help, /log)
  theme: load("theme", "dark"),
  seen: load("seen", {}),
  offline: false,
  newBuild: false,                  // the server has a newer app than this page
  draft: "",
  attaching: false,                 // files, a send or a dictation under way in the composer: no automatic reload
  pending: [],                      // messages on their way (shown dimmed until the server answers)
  replyTo: null,                    // the message being answered: {id, from, excerpt, color, icon, initial, image_url, featured}
  focusComposer: 0,                 // bumped to ask the composer for focus
  tab: load("tab", "live"),         // a project channel: live (the leader working) | channel (the relayed conversation)
  live: { events: [], offset: 0, transcript: null, state: "none", loading: true },
  page: "chat",                     // the middle column: chat (the open channel) | prs (the pull requests) | kanban
  kanban: null,                     // the agents' task board (/api/kanban); null = not loaded yet
  kanbanState: "ok", kanbanError: "",
  kanbanFilter: load("kanbanFilter", ""),   // a project name; "" = all
  task: null,                       // the card whose details are open
  prs: null,                        // open pull requests (null = not loaded yet)
  prsState: "ok",                   // ok | missing (this server has no inbox yet) | error
  prsError: "",
  prsFailed: [],                    // projects whose pull requests the server could not read
  review: null,                     // {mode: "diff"|"compare", project, branch | group}: the Diff / Compare panel
  notify: typeof Notification !== "undefined" ? Notification.permission : "unsupported",
});

export const isProject = ch => !String(ch).startsWith("_");        // #main, #deploy, #root, #home are not projects
export const superOf = ch => S.supers.find(x => x.channel === ch);
export const projectOf = ch => S.projects.find(p => p.project === ch);
export function label(ch) {
  if (ch === GENERAL) return "main";
  if (ch === DEPLOY) return "deploy";
  if (superOf(ch)) return superOf(ch).target;
  return projectOf(ch)?.alias || ch;
}
export const channels = () => [GENERAL, ...S.projects.map(p => p.project), DEPLOY, ...S.supers.map(x => x.channel)];
// one status for a project everywhere (sidebar, headers): attn = needs you (an approval, a privilege, a question),
// waiting = its turn ended asking you something, working, idle, asleep, none (no leader)
export function statusOf(p) {
  if (!p) return "none";
  if (S.requests.some(r => r.project === p.project) || S.superRequests.some(r => r.by === "@" + p.alias) || S.privileges.some(r => r.project === p.project)) return "attn";
  if (p.leader === "asleep" || p.leader === "none") return p.leader;
  if (p.live === "question") return "attn";
  if (p.live === "working" || p.leader === "working") return "working";
  if (p.live === "waiting") return "waiting";
  return "idle";
}
export const STATUS_TEXT = { attn: "needs you", waiting: "waiting for you", working: "working", idle: "idle", asleep: "asleep", none: "no leader" };
export const unread = p => p.project !== S.channel && p.last_ts > (S.seen[p.project] || 0);

// ---------------------------------------------------------------- toasts and long results
let toastId = 0;
export function toast(text, kind = "ok") {
  const id = ++toastId;
  S.toasts.push({ id, text: String(text), kind });
  setTimeout(() => { S.toasts = S.toasts.filter(t => t.id !== id); }, kind === "error" ? 6000 : 3500);
}
function showResult(text, title) {
  if (!text) return;
  if (text.length > 160 || text.split("\n").length > 2) S.sheet = { title: title || "Result", text };
  else toast(text);
}

// ---------------------------------------------------------------- loading
let feedToken = 0;

function checkBuild(server) {
  const tried = sessionStorage.getItem("raid.build");
  const busy = !!(S.draft.trim() || S.term || S.envs || S.review || S.attaching);
  const step = freshStep({ mine: buildOf(import.meta.url), server, hidden: document.visibilityState !== "visible", busy, tried });
  S.newBuild = !!step;
  if (step === "reload") { sessionStorage.setItem("raid.build", server); location.reload(); }
}

export async function refreshOverview() {
  try {
    const o = await get("overview");
    S.projects = o.projects || []; S.luna = o.luna || null; S.supers = o.supers || []; S.requests = o.requests || []; S.superRequests = o.super_requests || []; S.privileges = o.privileges || []; S.trust = o.trust || []; S.heavy = o.heavy || null; checkBuild(o.build);
    S.offline = false;
    if (!S.loaded) {                                  // first load: nothing is "unread" yet, and a gone channel resets
      S.loaded = true;
      let changed = false;
      for (const p of S.projects) if (!(p.project in S.seen)) { S.seen[p.project] = p.last_ts; changed = true; }
      if (changed) save("seen", S.seen);
      if (!channels().includes(S.channel)) select(GENERAL);
    }
  } catch (e) { if (e.message !== "login") S.offline = true; }
}

export async function refreshFeed() {
  const ch = S.channel, token = feedToken;
  const since = S.cards.length ? S.cards[S.cards.length - 1].ts : 0;
  try {
    const r = await get("feed", { channel: ch, since });
    if (token !== feedToken || ch !== S.channel) return;
    if (r.cards?.length) {
      const have = new Set(S.cards.map(c => c.id));
      const fresh = r.cards.filter(c => !have.has(c.id));
      if (fresh.length) S.cards = [...S.cards, ...fresh].slice(-600);
      markSeen(ch);
    }
    S.offline = false;
  } catch (e) { if (token === feedToken && e.message !== "login") S.offline = true; }
  finally { if (token === feedToken) S.feedLoading = false; }
}

export async function refreshActivity() {
  const ch = S.channel;
  if (!isProject(ch)) { S.activity = null; return; }
  try {
    const a = await get("activity", { project: ch });
    if (ch === S.channel) S.activity = a;
  } catch { /* the next poll tries again */ }
}

// the leader live: its transcript as events (incremental by byte offset; a new conversation starts over)
let liveToken = 0, liveBusy = false;
export async function refreshLive() {
  const ch = S.channel, token = liveToken;
  if (!isProject(ch) || S.tab !== "live" || liveBusy) return;
  liveBusy = true;                                   // one request at a time: two with the same offset would double events
  try {
    const params = { project: ch, offset: S.live.offset };
    if (S.live.transcript) params.transcript = S.live.transcript;
    const r = await get("live", params);
    if (token !== liveToken || ch !== S.channel) return;
    const evs = r.reset ? r.events : [...S.live.events, ...r.events];
    S.live = { events: evs.length > 800 ? evs.slice(-800) : evs, offset: r.offset, transcript: r.transcript, state: r.state, loading: false };
    const p = projectOf(ch); if (p && r.state !== "none") p.live = r.state;
  } catch (e) {
    if (token === liveToken) { S.live.loading = false; if (e.message !== "login") S.offline = true; }
  } finally { liveBusy = false; }
}
function resetLive() { liveToken++; S.live = { events: [], offset: 0, transcript: null, state: "none", loading: true }; }

export function setTab(t) {
  if (t === S.tab) return;
  S.tab = t; save("tab", t);
  if (t === "live") { resetLive(); refreshLive(); }
}

export async function interrupt(project = S.channel) {
  try { await post("interrupt", { project }); toast("interrupted (Esc)"); setTimeout(refreshLive, 400); }
  catch (e) { toast(e.message, "error"); }
}

export function markSeen(ch) {
  const p = projectOf(ch);
  const ts = Math.max(p?.last_ts || 0, S.cards.length ? S.cards[S.cards.length - 1].ts : 0);
  if (ts > (S.seen[ch] || 0)) { S.seen[ch] = ts; save("seen", S.seen); }
}

export function select(ch, view = "chat") {
  if (ch !== S.channel) {
    feedToken++;
    S.channel = ch; S.cards = []; S.feedLoading = true; S.activity = null; S.draft = ""; S.replyTo = null;
    save("channel", ch); resetLive();
    refreshFeed(); refreshActivity(); refreshLive();
  }
  S.page = "chat"; S.view = view; S.drawer = false;
  markSeen(ch);
}

export function step(delta) {
  const list = channels(), i = list.indexOf(S.channel);
  select(list[(i + delta + list.length) % list.length]);
}

// ---------------------------------------------------------------- pull requests
let prsBusy = null;
export function refreshPrs() {
  prsBusy ||= get("prs").then(r => { S.prs = r.prs || []; S.prsFailed = r.errors || []; S.prsState = "ok"; })
    .catch(e => {
      if (e.message === "login") return;
      S.prsState = e.status === 404 ? "missing" : "error"; S.prsError = e.message;
      if (e.status === 404) S.prs = null;
    })
    .finally(() => { prsBusy = null; });
  return prsBusy;
}

export function openPrs() {
  S.page = "prs"; S.view = "chat"; S.drawer = false; S.palette = false;
  refreshPrs();
}

// approve | fix | reject; the server's {message} is the toast, then the list is read again
export async function prAction(body) {
  let ok = false;
  try {
    const r = await post("pr-action", body);
    ok = !!r.ok;
    toast(r.message || (ok ? "done" : "it did not work"), ok ? "ok" : "error");
  } catch (e) { toast(e.message, "error"); }
  await prsBusy;                                       // a poll already on its way may still have the old list
  await refreshPrs();
  return ok;
}

// ---------------------------------------------------------------- the Kanban (#kanban)
let kanbanBusy = null, kanbanEpoch = 0;
export function refreshKanban() {
  if (kanbanBusy) return kanbanBusy;
  const epoch = kanbanEpoch;
  kanbanBusy = get("kanban", { since: todayStart() }).then(r => {
    if (epoch !== kanbanEpoch) return;                 // a card was moved while this was on its way: it is old
    S.kanban = r; S.kanbanState = "ok";
    if (S.kanbanFilter && !r.projects.some(p => p.project === S.kanbanFilter)) setKanbanFilter("");
  }).catch(e => {
    if (e.message === "login") return;
    S.kanbanState = e.status === 404 ? "missing" : "error"; S.kanbanError = e.message;
  }).finally(() => { kanbanBusy = null; });
  return kanbanBusy;
}

export function openKanban() {
  S.page = "kanban"; S.view = "chat"; S.drawer = false; S.palette = false;
  refreshKanban();
}

export function setKanbanFilter(project) { S.kanbanFilter = project; save("kanbanFilter", project); }

export async function moveTask(key, status) {
  const c = findCard(S.kanban?.columns, key);
  if (!c || c.status === status) return;
  kanbanEpoch++;
  S.kanban.columns = moveLocal(S.kanban.columns, key, status);
  try { await post("kanban/move", { project: c.project, id: c.id, status }); }
  catch (e) { toast(e.message, "error"); }              // the next read puts the card back
  await kanbanBusy;
  await refreshKanban();
}

export async function openTask(card) {
  S.task = { ...card, loading: true };
  await refreshTask();
}
export const closeTask = () => { S.task = null; };

async function refreshTask() {
  if (!S.task) return;
  const key = keyOf(S.task), { project, id } = S.task;
  try {
    const t = await get("kanban/task", { project, id });
    if (S.task && keyOf(S.task) === key) S.task = t;
  } catch (e) {
    if (S.task && keyOf(S.task) === key && S.task.loading) S.task = { ...S.task, loading: false, error: e.message };
  }
}

// polls: the open conversation every ~1.5 s, the list and the activity every ~3 s; slower while the tab is hidden
let tick = 0;
export function refreshUsage() { return get("usage").then(u => { S.usage = u; }).catch(() => {}); }

export function startPolling() {
  const loop = async () => {
    const hidden = document.visibilityState === "hidden";
    await Promise.all([S.page === "kanban" && !hidden && tick % 2 === 0 ? refreshKanban().then(refreshTask) : null,
      refreshFeed(), tick % 2 === 0 ? refreshOverview() : null, tick % 2 === 1 ? refreshActivity() : null,
      tick % 3 === 0 ? pollNotifications() : null]);
    if (!hidden && tick % 40 === 5) refreshUsage();                      // ~1 min
    if (!hidden && tick % (S.page === "prs" ? 7 : 40) === 3) refreshPrs();   // ~10 s on the page, ~1 min elsewhere
    tick++;
    setTimeout(loop, hidden ? 12000 : 1500);
  };
  refreshPrs(); refreshUsage();
  refreshOverview().then(() => { refreshActivity(); loop(); });
  const liveLoop = async () => {                     // the live view: every ~1 s while visible, paused while hidden
    if (document.visibilityState !== "hidden") await refreshLive();
    setTimeout(liveLoop, document.visibilityState === "hidden" ? 5000 : 1000);
  };
  liveLoop();
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") { if (S.page === "kanban") refreshKanban(); refreshFeed(); refreshOverview(); refreshLive(); }
  });
}

// ---------------------------------------------------------------- actions
// Reply: quote a card in the composer. An agent's alias (the form that wakes it) goes at the start of the box; your own
// lines and the crew's system lines get none.
export const replyHandle = from => (/^@[\w-]+$/.test(from || "") ? from : from === "luna" ? "@luna" : "");
export function startReply(c) {
  const mention = replyHandle(c.from);
  S.replyTo = { id: c.id, from: c.from === "you" ? "You" : c.from, excerpt: replyExcerpt(c), color: c.color || "system", icon: c.icon,
    initial: c.initial, image_url: c.image_url, featured: c.featured };
  if (mention && !S.draft.startsWith(mention + " ")) S.draft = mention + " " + S.draft.replace(/^@[\w-]+ /, "");
  S.focusComposer++;
}
export const cancelReply = () => { S.replyTo = null; };
export const replyExcerpt = c => String(c.display?.title || c.display?.summary || c.display?.body || c.display?.text || c.text || "")
  .replace(/\s+/g, " ").trim().slice(0, 160);

export async function chat(text, channel = S.channel, title = "", force = false, replyTo = "") {
  try {
    const r = await post("chat", { channel, text, force, ...(replyTo ? { reply_to: replyTo } : {}) });
    showResult(r.result || "sent", title || text.split(" ")[0]);
    setTimeout(refreshFeed, 400); setTimeout(refreshLive, 600); setTimeout(refreshActivity, 1200); setTimeout(refreshOverview, 1500);
    return true;
  } catch (e) { toast(e.message, "error"); return false; }
}

// Send now: a queued message into a busy leader (stop: Esc first)
export async function sendNow(project, id, stop = false) {
  try {
    const r = await post("inbox/force", { project, id, stop });
    toast(r.sent ? (stop ? "stopped and sent" : "sent now") : r.result, r.sent ? "ok" : "error");
  } catch (e) { toast(e.message, "error"); }
  refreshActivity(); setTimeout(refreshLive, 600);
}

export async function approve(id, ok) {
  try { await post("approve", { id, ok }); toast(ok ? "approved" : "denied"); }
  catch (e) { toast(e.message, "error"); }
  refreshOverview();
}

// a @root/@home task: nothing to type, only Approve or Decline
export async function decideSuper(id, ok) {
  try {
    const r = await post("approvals/decide", { id, approve: ok });
    toast(!ok ? "declined" : r.status === "sent" ? "approved: sent to the running session" : "approved");
  } catch (e) { toast(e.message, "error"); }
  refreshOverview();
}
export async function answerPrivilege(r, ok) {
  await chat(`/${ok ? "allow" : "deny"} @${r.alias}`, r.project);
  refreshOverview();
}

export function openTerm(project, pane, name) {
  if (!pane) return;
  S.term = { project, pane, name }; S.palette = false;
}
export const closeTerm = () => { S.term = null; S.focusComposer++; };

// a file's own bytes to /api/upload (XMLHttpRequest: fetch has no upload progress). -> {done: promise, abort()}
export function upload(file, channel, onProgress = () => {}) {
  const x = new XMLHttpRequest();
  const done = new Promise((resolve, reject) => {
    if (file.size > MAX_UPLOAD) return reject(new Error("file too big (max 500 MB)"));
    x.open("POST", base + "api/upload?" + new URLSearchParams({ project: channel, name: file.name || "pasted.png" }));
    x.setRequestHeader("Content-Type", "application/octet-stream");
    x.setRequestHeader("X-Raid", "1");
    x.upload.onprogress = e => { if (e.lengthComputable) onProgress(Math.round((e.loaded / e.total) * 100)); };
    x.onload = () => {
      let j = {};
      try { j = JSON.parse(x.responseText); } catch { /* not JSON */ }
      if (x.status === 401 && j.login) location.href = j.login;
      if (x.status === 200) resolve(j); else reject(new Error(j.error || `HTTP ${x.status}`));
    };
    x.onerror = () => reject(new Error("the upload failed (connection)"));
    x.onabort = () => reject(Object.assign(new Error("removed"), { aborted: true }));
    x.send(file);
  });
  return { done, abort: () => x.abort() };
}

export function openHeavy() { S.heavyOpen = true; S.palette = false; S.drawer = false; }
export function openModels() { S.modelsOpen = true; S.palette = false; S.drawer = false; }
export function openEnvs(project) { S.envs = project; S.palette = false; }
export function openPhone() { S.phone = true; S.palette = false; }

export function setTheme(t) {
  S.theme = t; save("theme", t);
}

// ---------------------------------------------------------------- review: diffs, comments, variants
export function openDiff(project, branch) { S.review = { mode: "diff", project, branch }; S.palette = false; }
export function openCompare(project, group) { S.review = { mode: "compare", project, group }; S.palette = false; }
export const closeReview = () => { S.review = null; S.focusComposer++; };

export async function comment(project, branch, file, line, text) {
  try {
    const r = await post("diff-comment", { project, branch, file, line, comment: text });
    toast(`sent to ${r.to}`); return true;
  } catch (e) { toast(e.message, "error"); return false; }
}

export async function pickVariant(group, winner) {
  try {
    const r = await post("pick", { group, winner });
    toast(`variant ${r.picked} kept` + (r.removed_worktrees.length ? `; removed ${r.removed_worktrees.join(", ")}` : ""));
    return true;
  } catch (e) { toast(e.message, "error"); return false; }
}

// ---------------------------------------------------------------- notifications (Approve / Deny)
// The page polls /api/notifications; while it is hidden, a new item with actions becomes a system notification (through
// the service worker, so its Approve / Deny buttons work even after the tab is closed). With Web Push subscribed, the
// server also wakes the service worker when the page is not open at all (sw.js fetches the same list).
const shown = new Set();
const b64ToBytes = s => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - s.length % 4) % 4)), c => c.charCodeAt(0));

export async function pollNotifications() {
  if (S.notify !== "granted") return;
  try {
    const { items } = await get("notifications");
    const reg = await navigator.serviceWorker?.getRegistration();
    for (const n of items || []) {
      if (shown.has(n.id)) continue;
      shown.add(n.id);
      if (document.visibilityState === "visible" || !reg) continue;     // the banner shows it while you look
      reg.showNotification(n.title, { body: n.body, tag: n.id, data: { id: n.id },
        actions: (n.actions || []).map(a => ({ action: a, title: a === "approve" ? "Approve" : "Deny" })) });
    }
  } catch { /* the next poll tries again */ }
}

export async function enableNotifications() {
  if (typeof Notification === "undefined") { toast("this browser has no notifications", "error"); return; }
  S.notify = await Notification.requestPermission();
  if (S.notify !== "granted") { toast("notifications are blocked for this site", "error"); return; }
  try {                                                // Web Push (needs https and a browser push service)
    const reg = await navigator.serviceWorker.ready;
    const { key } = await get("push-key");
    const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToBytes(key) });
    await post("push-subscribe", { subscription: sub.toJSON() });
    toast("notifications on (push too)");
  } catch { toast("notifications on while the app is open (push is not available here)"); }
  const { items } = await get("notifications").catch(() => ({ items: [] }));
  for (const n of items || []) shown.add(n.id);        // only what comes next
}
