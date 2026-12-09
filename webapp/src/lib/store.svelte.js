// The app's state and everything that talks to the server: the project list (/api/overview), the open channel's
// conversation (/api/feed, fetched incrementally with ?since=), its activity (/api/activity), chat, approvals, uploads.
import { get, post } from "./api.js";

export const GENERAL = "_general", DEPLOY = "_deploy";
const KEY = "devraid.";
const load = (k, d) => { try { const v = JSON.parse(localStorage.getItem(KEY + k)); return v ?? d; } catch { return d; } };
const save = (k, v) => { try { localStorage.setItem(KEY + k, JSON.stringify(v)); } catch { /* private mode */ } };

export const S = $state({
  projects: [], supers: [], requests: [], privileges: [], loaded: false,
  channel: load("channel", GENERAL),
  cards: [], feedLoading: true,
  activity: null,
  term: null,                       // {project, pane, name} of the open live terminal
  palette: false,
  view: "chat",                     // phone drill-down: list | chat | activity
  drawer: false,                    // medium screens: the activity drawer
  toasts: [],
  sheet: null,                      // {title, text}: a long command result (/help, /log)
  theme: load("theme", "dark"),
  seen: load("seen", {}),
  offline: false,
  draft: "",
  pending: [],                      // messages on their way (shown dimmed until the server answers)
  focusComposer: 0,                 // bumped to ask the composer for focus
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

export async function refreshOverview() {
  try {
    const o = await get("overview");
    S.projects = o.projects || []; S.supers = o.supers || []; S.requests = o.requests || []; S.privileges = o.privileges || [];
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

export function markSeen(ch) {
  const p = projectOf(ch);
  const ts = Math.max(p?.last_ts || 0, S.cards.length ? S.cards[S.cards.length - 1].ts : 0);
  if (ts > (S.seen[ch] || 0)) { S.seen[ch] = ts; save("seen", S.seen); }
}

export function select(ch, view = "chat") {
  if (ch !== S.channel) {
    feedToken++;
    S.channel = ch; S.cards = []; S.feedLoading = true; S.activity = null; S.draft = "";
    save("channel", ch);
    refreshFeed(); refreshActivity();
  }
  S.view = view; S.drawer = false;
  markSeen(ch);
}

export function step(delta) {
  const list = channels(), i = list.indexOf(S.channel);
  select(list[(i + delta + list.length) % list.length]);
}

// polls: the open conversation every ~1.5 s, the list and the activity every ~3 s; slower while the tab is hidden
let tick = 0;
export function startPolling() {
  const loop = async () => {
    const hidden = document.visibilityState === "hidden";
    await Promise.all([refreshFeed(), tick % 2 === 0 ? refreshOverview() : null, tick % 2 === 1 ? refreshActivity() : null]);
    tick++;
    setTimeout(loop, hidden ? 12000 : 1500);
  };
  refreshOverview().then(() => { refreshActivity(); loop(); });
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") { refreshFeed(); refreshOverview(); }
  });
}

// ---------------------------------------------------------------- actions
export async function chat(text, channel = S.channel, title = "") {
  try {
    const r = await post("chat", { channel, text });
    showResult(r.result || "sent", title || text.split(" ")[0]);
    setTimeout(refreshFeed, 400); setTimeout(refreshActivity, 1200); setTimeout(refreshOverview, 1500);
    return true;
  } catch (e) { toast(e.message, "error"); return false; }
}

export async function approve(id, ok) {
  try { await post("approve", { id, ok }); toast(ok ? "approved" : "denied"); }
  catch (e) { toast(e.message, "error"); }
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

export function upload(file, project) {
  return new Promise((resolve, reject) => {
    if (!/^image\/(png|jpeg|webp|gif)$/.test(file.type)) return reject(new Error("only png, jpg, webp or gif images"));
    if (file.size > 8 * 1024 * 1024) return reject(new Error("image too big (max 8 MB)"));
    const rd = new FileReader();
    rd.onerror = () => reject(new Error("could not read the image"));
    rd.onload = () => post("upload", { project, name: file.name || "pasted.png", data: rd.result }).then(resolve, reject);
    rd.readAsDataURL(file);
  });
}

export function setTheme(t) {
  S.theme = t; save("theme", t);
}
