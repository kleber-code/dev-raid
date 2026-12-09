// /dev/raid web panel. Plain JS, no framework. Everything that comes from agents/tasks/the PaaS is put in the page as
// TEXT (textContent), never as HTML. Routes live in the hash: #/  #/p/NAME  #/p/NAME/agents  #/p/NAME/agent/ID
// #/p/NAME/tasks  #/p/NAME/team  #/p/NAME/deploys
"use strict";
const $ = s => document.querySelector(s);
const SECTIONS = [["agents", "Agents"], ["tasks", "Tasks"], ["team", "Team"], ["deploys", "Deploys"]];
let S = { state: null, proj: null, route: [], timers: [], unsent: "" };

// ---------------------------------------------------------------- helpers
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat()) if (k != null && k !== false) el.append(k instanceof Node ? k : document.createTextNode(String(k)));
  return el;
}
function fill(el, ...kids) {           // replaceChildren that skips null/false (the browser's would print "null")
  el.replaceChildren(...kids.flat(Infinity).filter(k => k != null && k !== false)); return el;
}
async function api(path, body) {
  const opt = body ? { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json", "X-Raid": "1" },
                       body: JSON.stringify(body) } : { credentials: "same-origin" };
  const r = await fetch("api/" + path, opt);
  const j = await r.json().catch(() => ({ error: "unexpected answer (" + r.status + ")" }));
  if (r.status === 401 && j.login) { location.href = j.login; throw new Error("login"); }
  if (!r.ok) throw new Error(j.error || ("HTTP " + r.status));
  return j;
}
function toast(msg, err) {
  const t = $("#toast"); t.textContent = msg; t.className = err ? "err" : ""; t.hidden = false;
  clearTimeout(toast.t); toast.t = setTimeout(() => (t.hidden = true), err ? 5000 : 2500);
}
async function run(fn, ok) { try { const r = await fn(); if (ok) toast(ok); return r; } catch (e) { if (e.message !== "login") toast(e.message, true); } }
function every(ms, fn) { fn(); S.timers.push(setInterval(fn, ms)); }
function stopTimers() { S.timers.forEach(clearInterval); S.timers = []; }
const go = hash => { location.hash = hash; };
const enc = encodeURIComponent;
const when = ts => new Date(ts * 1000).toLocaleString([], { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });

function sheet(build) {               // bottom dialog; build(close) returns the content
  const s = $("#sheet"), b = $("#sheet-body"); fill(b);
  const close = () => { s.hidden = true; fill(b); };
  b.append(...[].concat(build(close))); s.hidden = false;
  s.onclick = e => { if (e.target === s) close(); };
  return close;
}
function confirmSheet(question, yesLabel, danger) {
  return new Promise(res => sheet(close => [h("h3", {}, question), h("div", { class: "actions" },
    h("button", { class: "btn", onclick: () => { close(); res(false); } }, "Cancel"),
    h("button", { class: "btn " + (danger ? "danger" : "primary"), onclick: () => { close(); res(true); } }, yesLabel || "Yes"))]));
}

// ---------------------------------------------------------------- global state (projects, approvals, plan)
async function loadState() {
  const st = await run(() => api("state")); if (!st) return;
  S.state = st;
  const pl = st.plan || {}; const parts = [];
  if (pl.five_hour != null) parts.push("5h " + Math.round(pl.five_hour) + "%");
  if (pl.seven_day != null) parts.push("7d " + Math.round(pl.seven_day) + "%");
  $("#plan").textContent = parts.join(" · ");
  const ap = $("#approvals"); const n = (st.requests || []).length;
  ap.hidden = !n; ap.textContent = n ? `${n} request${n > 1 ? "s" : ""} from agents waiting for you — tap to answer` : "";
  ap.onclick = answerApprovals;
  renderSide();
  if (S.route[0] === "home") renderHome();
}
async function answerApprovals() {
  for (const r of (S.state.requests || [])) {
    const ok = await new Promise(res => sheet(close => [
      h("h3", {}, `${r.project} · ${r.kind}`), h("pre", {}, String(r.detail || "")),
      h("div", { class: "actions" },
        h("button", { class: "btn danger", onclick: () => { close(); res(false); } }, "Deny"),
        h("button", { class: "btn primary", onclick: () => { close(); res(true); } }, "Approve"),
        h("button", { class: "btn", onclick: () => { close(); res(null); } }, "Later"))]));
    if (ok === null) break;
    await run(() => api("approve", { id: r.id, ok }), ok ? "approved" : "denied");
  }
  loadState();
}

// ---------------------------------------------------------------- sidebar (wide screens) and home (phone)
function projectRow(p, onclick, sel) {
  return h("button", { class: "row" + (sel ? " sel" : ""), onclick },
    h("span", { class: "dot" + (p.on ? " on" : "") }),
    h("span", { class: "main" }, h("div", { class: "name" }, p.name),
      h("div", { class: "sub" }, [p.on ? "running" : "stopped", p.app ? "app " + p.app : null].filter(Boolean).join(" · "))),
    p.tasks_open ? h("span", { class: "badge hot" }, p.tasks_open) : null);
}
function renderSide() {
  const side = $("#side"); if (!S.state) return;
  fill(side, h("h2", {}, "Projects"), ...S.state.projects.map(p => {
    const sel = p.name === S.proj;
    const box = h("div", {}, projectRow(p, () => go(`#/p/${enc(p.name)}/${S.route[2] || "agents"}`), sel && !S.route[2]));
    if (sel) box.append(h("div", { class: "secs" }, ...SECTIONS.map(([id, label]) =>
      h("button", { class: "row" + (S.route[2] === id ? " sel" : ""), onclick: () => go(`#/p/${enc(p.name)}/${id}`) }, label))));
    return box;
  }));
}
function renderHome() {
  const v = $("#view");
  if (!S.state) return;
  if (!S.state.projects.length) return fill(v, h("p", { class: "muted pad" }, "No projects on this server yet."));
  fill(v, h("h2", {}, "Projects · " + S.state.host),
    h("div", { class: "list" }, ...S.state.projects.map(p => projectRow(p, () => go(`#/p/${enc(p.name)}`)))));
}

// ---------------------------------------------------------------- project home (phone): its sections
let P = null;                         // latest /api/project for the current project
async function loadProject() {
  const d = await run(() => api("project?project=" + enc(S.proj))); if (!d) return null;
  P = d; return d;
}
function sectionsView() {
  const v = $("#view");
  const draw = () => {
    if (!P) return;
    const agents = P.panes.filter(x => x.agent).length, open = P.tasks.filter(t => t.status === "todo" || t.status === "doing").length;
    const sub = { agents: agents ? `${agents} running` : (P.on ? "none" : "project stopped"),
      tasks: open ? `${open} open` + (P.night ? " · night shift ON" : "") : (P.night ? "night shift ON" : "nothing queued"),
      team: P.team.length ? "last: " + P.team[P.team.length - 1].text.slice(0, 60) : "no messages",
      deploys: P.app ? `${P.app}` + ((P.deploys || []).some(r => r.estado === "falhou") ? " · has failures" : "") : "not linked" };
    fill(v, 
      h("div", { class: "muted meta" }, [P.branch, P.dirty ? P.dirty + " changed" : null, P.on ? "running" : "stopped"].filter(Boolean).join(" · ")),
      !P.on ? h("div", { class: "actions" }, h("button", { class: "btn primary", onclick: () => run(() => api("start", { project: S.proj }), "started").then(refresh) }, "Start project")) : null,
      h("div", { class: "list mt" }, ...SECTIONS.map(([id, label]) =>
        h("button", { class: "row", onclick: () => go(`#/p/${enc(S.proj)}/${id}`) },
          h("span", { class: "main" }, h("div", { class: "name" }, label), h("div", { class: "sub" }, sub[id])), h("span", { class: "chev" }, "›")))));
  };
  const refresh = () => loadProject().then(draw);
  every(4000, refresh);
}

// ---------------------------------------------------------------- agents: live screens
function agentsView() {
  const v = $("#view"); const grid = h("div", { class: "screens" }); const cards = {};
  fill(v, h("div", { class: "actions" },
      h("button", { class: "btn primary", onclick: newAgent }, "+ New agent")), grid);
  const draw = () => {
    if (!P) return;
    grid.classList.toggle("empty", !P.on || !P.panes.length);
    if (!P.on) { fill(grid, h("p", { class: "muted" }, "This project is not running."),
      h("button", { class: "btn primary", onclick: () => run(() => api("start", { project: S.proj }), "started") }, "Start project")); return; }
    if (!P.panes.length) { fill(grid, h("p", { class: "muted" }, "No agents yet. Tap “New agent”.")); return; }
    const ids = P.panes.map(x => x.id).join(",");
    if (grid.dataset.ids !== ids) {
      grid.dataset.ids = ids; fill(grid);
      for (const pn of P.panes) {
        const pre = h("pre", { class: "term" }, "…");
        const sub = h("span", { class: "sub" });
        cards[pn.id] = { pre, sub };
        grid.append(h("button", { class: "screen-card", onclick: () => go(`#/p/${enc(S.proj)}/agent/${enc(pn.id)}`) },
          h("header", {}, h("span", { class: "dot" + (pn.busy ? " busy" : " on") }), pn.title + (pn.agent ? "" : " · " + pn.cmd), sub), pre));
      }
    }
    for (const pn of P.panes) if (cards[pn.id]) cards[pn.id].sub.textContent = pn.busy ? "working" : "idle";
  };
  every(3000, () => loadProject().then(draw));
  every(1600, async () => {
    if (!P) return;
    for (const pn of P.panes) {
      const c = cards[pn.id]; if (!c) continue;
      const s = await api(`screen?project=${enc(S.proj)}&pane=${enc(pn.id)}&lines=40`).catch(() => null);
      if (s) { const lines = s.text.replace(/\s+$/, "").split("\n"); c.pre.textContent = lines.slice(-12).join("\n"); }
    }
  });
}
function newAgent() {
  const presets = (S.state.presets || []).filter(p => !p.terminal);
  sheet(close => {
    const sel = h("select", {}, ...presets.map(p => h("option", { value: p.name }, p.name)));
    const wt = h("input", { type: "checkbox", checked: true });
    const task = h("textarea", { placeholder: "First task (optional), e.g. review the open PR" });
    return [h("h3", {}, "New agent"), h("label", {}, "Agent"), sel,
      h("label", { class: "check" }, wt, "Own git worktree (recommended for parallel work)"),
      h("label", {}, "Task"), task,
      h("div", { class: "actions" }, h("button", { class: "btn", onclick: close }, "Cancel"),
        h("button", { class: "btn primary", onclick: async () => {
          close(); await run(() => api("spawn", { project: S.proj, agent: sel.value, worktree: wt.checked, prompt: task.value }), "agent opened");
        } }, "Open"))];
  });
}

// ---------------------------------------------------------------- one agent: big live screen, quick keys, message box
function agentView(pid) {
  const v = $("#view"); const pre = h("pre", { class: "term", id: "agent-screen" }, "…");
  let stick = true; pre.addEventListener("scroll", () => { stick = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 30; });
  const key = k => run(() => api("key", { project: S.proj, pane: pid, key: k }));
  const keys = [["Enter", "enter"], ["Esc", "esc"], ["↑", "up"], ["↓", "down"], ["Ctrl+C", "ctrl-c"], ["1", "1"], ["2", "2"], ["3", "3"], ["y", "y"], ["n", "n"]];
  const input = h("input", { placeholder: "Message to the agent…", enterkeyhint: "send" });
  const send = async () => { const t = input.value.trim(); if (!t) return; input.value = ""; await run(() => api("send", { project: S.proj, pane: pid, text: t })); };
  input.addEventListener("keydown", e => { if (e.key === "Enter") send(); });
  fill(v, pre, h("div", { class: "keys" }, ...keys.map(([l, k]) => h("button", { class: "btn", onclick: () => key(k) }, l))),
    h("div", { class: "actions" }, h("button", { class: "btn danger", onclick: async () => {
      if (await confirmSheet("Close this agent? What it is doing stops.", "Close it", true)) {
        await run(() => api("close", { project: S.proj, pane: pid }), "closed"); go(`#/p/${enc(S.proj)}/agents`);
      } } }, "Close agent")),
    h("div", { class: "composer" }, input, h("button", { class: "btn primary", onclick: send }, "Send")));
  every(1000, async () => {
    const s = await api(`screen?project=${enc(S.proj)}&pane=${enc(pid)}&lines=400`).catch(e => { if (/not open/.test(e.message)) go(`#/p/${enc(S.proj)}/agents`); return null; });
    if (s && pre.textContent !== s.text) { pre.textContent = s.text; if (stick) pre.scrollTop = pre.scrollHeight; }
  });
  loadProject().then(d => { const pn = d && d.panes.find(x => x.id === pid); if (pn) $("#title").textContent = pn.title; });
}

// ---------------------------------------------------------------- tasks + night shift
function tasksView() {
  const v = $("#view"); const night = h("div"); const list = h("div", { class: "list" });
  const input = h("input", { placeholder: "New task, e.g. fix the login page on mobile", enterkeyhint: "done" });
  const add = async () => { const t = input.value.trim(); if (!t) return; input.value = "";
    await run(() => api("task", { project: S.proj, title: t }), "task added"); refresh(); };
  input.addEventListener("keydown", e => { if (e.key === "Enter") add(); });
  fill(v, night, h("h2", {}, "Tasks"), list, h("div", { class: "composer" }, input, h("button", { class: "btn primary", onclick: add }, "Add")));
  const toggleNight = async () => {
    if (P.night) {
      if (await confirmSheet("Stop the night shift? Agents already working keep going.", "Stop")) await run(() => api("night", { project: S.proj, on: false }), "night shift stopped");
    } else {
      const presets = (S.state.presets || []).filter(p => !p.terminal);
      await new Promise(res => sheet(close => {
        const sel = h("select", {}, ...presets.map(p => h("option", { value: p.name }, p.name)));
        return [h("h3", {}, "Start the night shift"), h("p", { class: "muted" }, "Agents pick up the open tasks one by one, each on its own branch, and report in Team."),
          h("label", {}, "Agent that does the tasks"), sel,
          h("div", { class: "actions" }, h("button", { class: "btn", onclick: () => { close(); res(); } }, "Cancel"),
            h("button", { class: "btn primary", onclick: async () => { close(); await run(() => api("night", { project: S.proj, on: true, agent: sel.value }), "night shift ON"); res(); } }, "Start"))];
      }));
    }
    refresh();
  };
  const draw = () => {
    if (!P) return;
    fill(night, h("div", { class: "night" }, h("div", { class: "main" }, h("div", { class: "name" }, "Night shift"),
      h("div", { class: "sub muted" }, P.night ? "ON — agents are picking up the open tasks" : "off")),
      h("button", { class: "switch" + (P.night ? " on" : ""), "aria-label": "Night shift", onclick: toggleNight })));
    if (!P.tasks.length) return fill(list, h("p", { class: "muted" }, "No tasks yet. Add one below."));
    const icon = { todo: "·", doing: "…", done: "✓", blocked: "!" };
    fill(list, ...P.tasks.slice().reverse().map(t => h("button", { class: "row", onclick: () => taskSheet(t) },
      h("span", { class: "ticon st-" + t.status }, icon[t.status] || "?"),
      h("span", { class: "main" }, h("div", { class: "name" }, t.title), h("div", { class: "sub" }, t.status + (t.owner ? " · " + t.owner : ""))))));
  };
  const refresh = () => loadProject().then(draw);
  every(4000, refresh);
}
function taskSheet(t) {
  sheet(close => [h("h3", {}, t.title), h("p", { class: "muted" }, `${t.status} · by ${t.by}` + (t.owner ? ` · ${t.owner}` : "")),
    t.result ? [h("label", {}, "Result"), h("pre", {}, t.result)] : null,
    t.detail ? [h("label", {}, "Details"), h("pre", {}, t.detail)] : null,
    h("div", { class: "actions" }, h("button", { class: "btn", onclick: close }, "Close"),
      h("button", { class: "btn danger", onclick: async () => { close(); if (await confirmSheet("Delete this task?", "Delete", true))
        await run(() => api("task/delete", { project: S.proj, id: t.id }), "deleted"); } }, "Delete"))]);
}

// ---------------------------------------------------------------- team chat
function teamView() {
  const v = $("#view"); const chat = h("div", { class: "chat" });
  const to = h("select", {}, h("option", { value: "all" }, "Everyone"));
  const input = h("input", { placeholder: "Message the agents…", enterkeyhint: "send" });
  const send = async () => { const t = input.value.trim(); if (!t) return; input.value = "";
    await run(() => api("team", { project: S.proj, to: to.value, text: t })); refresh(true); };
  input.addEventListener("keydown", e => { if (e.key === "Enter") send(); });
  fill(v, chat, h("div", { class: "composer" }, to, input, h("button", { class: "btn primary", onclick: send }, "Send")));
  let last = 0;
  const draw = (force) => {
    if (!P) return;
    const names = P.panes.filter(x => x.agent).map(x => x.title).join("|");
    if (to.dataset.names !== names) { const cur = to.value; to.dataset.names = names;
      fill(to, h("option", { value: "all" }, "Everyone"), ...P.panes.filter(x => x.agent).map(x => h("option", { value: x.title }, x.title)));
      to.value = [...to.options].some(o => o.value === cur) ? cur : "all"; }
    const newest = P.team.length ? P.team[P.team.length - 1].ts : 0;
    if (newest === last && !force) return; last = newest;
    if (!P.team.length) return fill(chat, h("p", { class: "muted" }, "No messages yet."));
    fill(chat, ...P.team.map(m => h("div", { class: "msg" + (m.from === "human" ? " me" : "") },
      h("span", { class: "who" }, `${m.from === "human" ? "you" : m.from} → ${m.to === "human" ? "you" : m.to} · ${when(m.ts)}`), m.text)));
    window.scrollTo(0, document.body.scrollHeight);
  };
  const refresh = f => loadProject().then(() => draw(f));
  every(3000, refresh);
}

// ---------------------------------------------------------------- deploys (Satela)
function deploysView() {
  const v = $("#view"); const list = h("div", { class: "list" }); const top = h("div");
  fill(v, top, list);
  const draw = () => {
    if (!P) return;
    if (!P.app) { fill(top, h("p", { class: "muted" }, "This project is not linked to a Satela app."),
      h("p", { class: "muted" }, `Link it once on the server: raidpoint satela link ${S.proj} <app>`)); fill(list); return; }
    fill(top, h("div", { class: "actions" }, h("button", { class: "btn", onclick: async () => {
      if (await confirmSheet(`Redeploy ${P.app} now? It builds and publishes the current version.`, "Redeploy")) await run(() => api("redeploy", { project: S.proj }), "redeploy requested");
    } }, "Redeploy " + P.app)));
    if (P.deploys_error) return fill(list, h("p", { class: "st-falhou" }, P.deploys_error));
    fill(list, ...(P.deploys || []).map(r => h("button", { class: "row", onclick: () => releaseSheet(r) },
      h("span", { class: "main" }, h("div", { class: "name" }, (r.versao || "").slice(0, 7) + "  ", h("span", { class: "st-" + r.estado }, r.estado)),
        h("div", { class: "sub" }, ((r.criada_em || "").slice(0, 16).replace("T", " ")) + " · " + ((r.mensagem || "").split("\n")[0]))), h("span", { class: "chev" }, "›"))));
  };
  every(15000, () => loadProject().then(draw));
}
function releaseSheet(r) {
  sheet(close => {
    const pre = h("pre", {}, "loading the deploy log…");
    api(`deploy-log?project=${enc(S.proj)}&release=${enc(r.id)}`).then(d => { pre.textContent = d.text || "(empty)"; pre.scrollTop = pre.scrollHeight; })
      .catch(e => { pre.textContent = e.message; });
    return [h("h3", {}, `${(r.versao || "").slice(0, 7)} · ${r.estado}`), h("p", { class: "muted" }, (r.mensagem || "").split("\n")[0]), pre,
      h("div", { class: "actions" }, h("button", { class: "btn", onclick: close }, "Close"),
        r.pode_voltar_para_ela ? h("button", { class: "btn danger", onclick: async () => { close();
          if (await confirmSheet(`ROLL BACK ${P.app} to ${(r.versao || "").slice(0, 7)}? This changes production.`, "Roll back", true))
            await run(() => api("rollback", { project: S.proj, release: r.id }), "rollback requested"); } }, "Roll back to this") : null)];
  });
}

// ---------------------------------------------------------------- router
function route() {
  stopTimers(); P = null; window.scrollTo(0, 0);
  const parts = location.hash.replace(/^#\/?/, "").split("/").map(decodeURIComponent).filter(Boolean);
  const back = $("#back"); const title = $("#title");
  if (parts[0] !== "p" || !parts[1]) {
    S.route = ["home"]; S.proj = null; back.hidden = true; title.textContent = "/dev/raid";
    if (window.matchMedia("(min-width: 900px)").matches && S.state && S.state.projects.length) return go(`#/p/${enc(S.state.projects[0].name)}/agents`);
    renderSide(); return renderHome();
  }
  S.proj = parts[1]; S.route = ["p", parts[1], parts[2] || null, parts[3] || null];
  back.hidden = false;
  const sec = parts[2];
  title.textContent = sec && sec !== "agent" ? `${S.proj} · ${SECTIONS.find(x => x[0] === sec)?.[1] || sec}` : S.proj;
  back.onclick = () => go(sec === "agent" ? `#/p/${enc(S.proj)}/agents` : sec ? `#/p/${enc(S.proj)}` : "#/");
  renderSide();
  if (!sec) return window.matchMedia("(min-width: 900px)").matches ? go(`#/p/${enc(S.proj)}/agents`) : sectionsView();
  const views = { agents: agentsView, tasks: tasksView, team: teamView, deploys: deploysView };
  if (views[sec]) views[sec]();
  else if (sec === "agent" && parts[3]) agentView(parts[3]);
  else go("#/");
}

window.addEventListener("hashchange", route);
loadState().then(route);
setInterval(loadState, 5000);
if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js", { scope: "./" }).catch(() => {});
