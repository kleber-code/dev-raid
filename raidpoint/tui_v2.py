"""/dev/raid in the terminal, redesigned around the daily loop: talk to a project's leader -> watch it work -> review the
result -> merge/deploy. Projects on the left, the project's conversation in the middle (results, tasks and deploys are
cards inside it), what is happening now on the right, a live terminal split under the conversation.

Keys you can see: Ctrl+P finds anything (projects, terminals, actions, themes); Ctrl+X opens a small menu of actions;
F1 lists every key. All the logic is crew.feed/activity/overview/chat, shared with the web app; this file only draws.
Text from agents is always plain text."""
import os, time

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.command import Hit, Hits, Provider
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Footer, Input, Label, ListItem, ListView, RichLog, Static

from . import core, crew
from .tui_app import AgentScreen, Ask, Pick, Reader, PaneView, send_key, LEAVE_TYPING

SPECIAL = (crew.GENERAL, crew.DEPLOY)
LEADER_KEYS = [  # Ctrl+X menu: key, label, action
    ("t", "terminal of the leader (split)", "term_leader"), ("o", "open a terminal…", "terminals"),
    ("f", "terminal full screen", "term_full"), ("x", "close the terminal", "term_close"),
    ("w", "start a worker…", "worker"), ("n", "new task…", "task"), ("k", "wake the leader", "wake"),
    ("s", "put the leader to sleep", "sleep"), ("a", "approvals / allow", "approvals"), ("d", "last deploy log", "deploy_log"),
    ("c", "clear this conversation", "clear"), ("p", "palette (find anything)", "palette"), ("h", "all keys", "help"),
]
KEYS_TEXT = """KEYS

  Ctrl+P          find anything: projects, terminals, actions, themes
  Ctrl+X          the action menu (shows its keys)
  Alt+↑ / Alt+↓   previous / next project          Alt+1..9  jump to a project
  Tab             message box → activity → projects
  Enter (activity) open that leader / worker / terminal in the split panel
  In a terminal   everything you type goes to the agent · Esc Esc or Ctrl+X back
  F1              this help                        Ctrl+Q    quit

MESSAGE BOX

  text            to this project's leader (it wakes up) · in #main: to Suna
  @alias text     wake / talk to any leader        @suna text  the master
  /task /worker /stop /steer /think /allow /deny /redeploy /log /clear /help"""


class LeaderMenu(ModalScreen):
    """Ctrl+X: a small menu that also teaches the keys; returns the chosen action (or None)"""
    BINDINGS = [Binding("escape,ctrl+x", "dismiss(None)", "close")]
    CSS = """
    LeaderMenu { align: center bottom; }
    #menu { width: 54; height: auto; margin-bottom: 2; padding: 1 2; background: $panel; border: round $accent; }
    """
    def compose(self):
        t = Text("Ctrl+X  ", style="bold")
        for k, label, _ in LEADER_KEYS:
            t.append(f"\n  {k}", style=f"bold {self.app.c('accent')}"); t.append(f"  {label}")
        t.append("\n  1-9", style="bold"); t.append("  go to project N")
        yield Static(t, id="menu")
    def on_key(self, e):
        for k, _, action in LEADER_KEYS:
            if e.key == k:
                e.stop(); self.dismiss(action); return
        if e.key.isdigit() and e.key != "0":
            e.stop(); self.dismiss(f"jump:{int(e.key) - 1}")


class RaidCommands(Provider):
    """Ctrl+P: everything the app can do, fuzzy-matched"""
    async def search(self, query: str) -> Hits:
        m = self.matcher(query)
        for label, helptext, cb in self.app.palette_items():
            score = m.match(label)
            if score > 0: yield Hit(score, m.highlight(label), cb, help=helptext)


class Raid(App):
    TITLE = "/dev/raid"
    COMMANDS = App.COMMANDS | {RaidCommands}
    CSS = """
    Screen { background: $background; }
    #bar { height: 1; background: $panel; color: $text; padding: 0 1; }
    #projects { width: 24; background: $surface; border-right: solid $panel-lighten-1; }
    #projects > ListItem { padding: 0 1; height: 1; background: $surface; }
    #projects > ListItem.--highlight { background: $panel-lighten-1; }
    #projects:focus > ListItem.--highlight { background: $accent 30%; }
    #center { width: 1fr; }
    #banner { height: 1; background: $warning; color: $background; text-style: bold; padding: 0 1; display: none; }
    #banner.show { display: block; }
    #conv { height: 1fr; background: $background; border: none; padding: 1 2 0 2; scrollbar-size-vertical: 1; }
    #termpanel { height: 50%; display: none; border-top: solid $accent; }
    #termpanel.show { display: block; }
    #termbar { height: 1; background: $panel; color: $text-muted; padding: 0 1; }
    #term { height: 1fr; border: none; padding: 0 1; background: $background; }
    #term:focus { background: $background; }
    #input { dock: bottom; height: 3; margin: 1 2 1 2; border: round $panel-lighten-2; background: $surface; }
    #input:focus { border: round $accent; }
    #activity { width: 30; background: $surface; border-left: solid $panel-lighten-1; }
    #activity > ListItem { padding: 0 1; height: auto; background: $surface; }
    #activity > ListItem.--highlight { background: $panel-lighten-1; }
    #activity:focus > ListItem.--highlight { background: $accent 30%; }
    Screen.compact #activity { display: none; }
    Screen.compact #projects { width: 100%; }
    Screen.compact #center { display: none; }
    Screen.compact.reading #projects { display: none; }
    Screen.compact.reading #center { display: block; }
    """
    BINDINGS = [
        Binding("ctrl+x", "leader", "menu", priority=True),
        Binding("alt+up", "move(-1)", "prev project", priority=True),
        Binding("alt+down", "move(1)", "next project", priority=True),
        Binding("ctrl+up", "move(-1)", show=False, priority=True),
        Binding("ctrl+down", "move(1)", show=False, priority=True),
        *[Binding(f"alt+{i}", f"jump({i - 1})", show=False, priority=True) for i in range(1, 10)],
        Binding("f1", "help", "keys", priority=True),
        Binding("f2", "terminals", "terminals", priority=True),
    ]

    def __init__(self):
        super().__init__()
        self.channel = crew.GENERAL; self.rows = []; self.act = {}; self._last = {}; self._seen = {}
        self._seq = 0; self._painted = 0; self._sig = None; self._act_sig = None; self.term_pid = None; self._esc = None
        try: self.theme = (core.load_config().get("tui") or {}).get("theme") or "catppuccin-mocha"
        except Exception: self.theme = "textual-dark"

    def c(self, name):
        """a theme colour usable in rich Text (the CSS variables like text-muted are not colours)"""
        if name in ("text-muted", "muted"): return "dim"
        th = self.current_theme
        v = getattr(th, name, None) if th else None
        return str(v) if v else ""

    def compose(self) -> ComposeResult:
        yield Static(id="bar")
        with Horizontal():
            yield ListView(id="projects")
            with Vertical(id="center"):
                yield Static(id="banner")
                yield RichLog(id="conv", wrap=True, markup=False, auto_scroll=True, min_width=20)
                with Vertical(id="termpanel"):
                    yield Static(id="termbar")
                    yield PaneView("", "", id="term")
                yield Input(id="input", placeholder="message the leader · @alias · /help · Ctrl+X menu · Ctrl+P find")
            yield ListView(id="activity")
        yield Footer()

    def on_mount(self):
        self.reload(); self.set_interval(2, self.reload); self.set_interval(0.4, self.refresh_term)
        self.query_one("#input").focus(); self._compact()

    def _compact(self): self.screen.set_class(self.size.width < 90, "compact")
    def on_resize(self, e): self._compact()

    # ---------------- data
    def reload(self):
        self._seq += 1; self._gather(self.channel, self._seq)

    @work(thread=True, group="gather")
    def _gather(self, ch, seq):
        rows = crew.overview()
        new = crew.feed(ch, since=self._last.get(ch, 0))
        act = crew.activity(ch) if ch not in SPECIAL else {}
        reqs = len(core.pending_requests()) + len(crew.privileges("pending"))
        plan = core.plan_status() or {}
        self.call_from_thread(self._apply, seq, ch, rows, new, act, reqs, plan)

    def _apply(self, seq, ch, rows, new, act, reqs, plan):
        if seq < self._painted or ch != self.channel: return
        self._painted = seq; self.rows = rows; self.act = act
        # top bar
        pl = " · ".join(f"{lbl} {plan[k]['used_percentage']:.0f}%" for k, lbl in (("five_hour", "5h"), ("seven_day", "7d"))
                        if isinstance(plan.get(k), dict) and plan[k].get("used_percentage") is not None)
        acc = self.c("accent")
        if ch == crew.GENERAL: where = Text.assemble(("#main ", f"bold {acc}"), ("you, Suna and every leader — type to talk to Suna", "dim"))
        elif ch == crew.DEPLOY: where = Text.assemble(("#deploy ", f"bold {acc}"), ("every deploy of every app", "dim"))
        else:
            ld = act.get("leader", {})
            where = Text.assemble((f"#{act.get('alias', ch)} ", f"bold {acc}"), (ch, ""),
                                  (f"  ·  @{act.get('alias', ch)} {ld.get('state', '?')}" + (f" ({ld['model'].split(':')[-1]})" if ld.get("model") else ""), "dim"),
                                  (f"  ·  {len(act.get('workers', []))} workers" if act.get("workers") else "", "dim"),
                                  (f"  ·  app {act['app']}" if act.get("app") else "", "dim"))
        self.query_one("#bar", Static).update(Text.assemble(("/dev/raid ", "bold"), "▸ ", where, (f"   {pl}" if pl else "", "dim")))
        # banner
        b = self.query_one("#banner", Static)
        if reqs: b.update(f" {reqs} waiting for you — Ctrl+X a "); b.add_class("show")
        else: b.remove_class("show")
        # project list
        self._paint_projects(rows)
        # conversation
        conv = self.query_one("#conv", RichLog)
        if conv.size.width < 30 and new:
            self.call_after_refresh(self.reload); new = []
        prev = self._seen.get(ch)
        for c in new:
            conv.write(self.card(c, prev)); prev = c; self._last[ch] = c["ts"]
        self._seen[ch] = prev
        # activity
        self._paint_activity(act)

    def _paint_projects(self, rows):
        chans = [(crew.GENERAL, "main", "", 0), (crew.DEPLOY, "deploy", "", 0)] + [
            (r["project"], r["alias"], r["leader"], r["open"]) for r in rows]
        sig = tuple((c, l, o) for c, _, l, o in chans) + (self.channel,)
        if sig == self._sig: return
        self._sig = sig; lv = self.query_one("#projects", ListView); lv.clear(); self._chans = [c for c, *_ in chans]
        for c, name, leader, opn in chans:
            dot, col = {"working": ("◆", "warning"), "idle": ("●", "success"), "asleep": ("○", "text-muted")}.get(leader, (" ", "text-muted"))
            if c in SPECIAL: dot, col = "#", "accent"
            t = Text.assemble((f"{dot} ", self.c(col)), (name, "bold" if c == self.channel else ""),
                              (f"  {opn}" if opn else "", self.c("text-muted")))
            lv.append(ListItem(Label(t), name=c))
        if self.channel in self._chans: self.call_after_refresh(lambda: setattr(lv, "index", self._chans.index(self.channel)))

    def _paint_activity(self, act):
        items = []
        if act:
            ld = act["leader"]
            items.append(("h", "LEADER", None))
            items.append(("lead", f"{'◆' if ld['state'] == 'working' else '●' if ld['state'] == 'idle' else '○'} @{act['alias']}  {ld['state']}"
                          + (f"\n   {ld['model'].split(':')[-1]}" if ld.get("model") else "") + (f"\n   {ld['queued']} waiting" if ld.get("queued") else ""), ld.get("pane")))
            if act["workers"]:
                items.append(("h", "WORKERS", None))
                for w in act["workers"]:
                    items.append(("w", f"{'◆' if w['state'] == 'working' else '●'} {w['name']}  {w['model'].split(':')[-1]}\n   {w['task'][:50]}", w["pane"]))
            if act["terminals"]:
                items.append(("h", "TERMINALS", None))
                for x in act["terminals"]: items.append(("t", f"› {x['name']}  {x['cmd']}", x["pane"]))
            if act["tasks"]:
                items.append(("h", f"TASKS {len(act['tasks'])}", None))
                for t in act["tasks"][:8]:
                    items.append(("task", f"{ {'todo': '·', 'doing': '…', 'blocked': '!'}.get(t['status'], '?')} {t['title'][:60]}", None))
        sig = tuple((k, l, p) for k, l, p in items)
        if sig == self._act_sig: return
        self._act_sig = sig; lv = self.query_one("#activity", ListView); lv.clear(); self._act_items = items
        muted = self.c("text-muted")
        for k, label, pid in items:
            if k == "h": lv.append(ListItem(Label(Text(label, style=f"bold {muted}")), disabled=True)); continue
            lv.append(ListItem(Label(Text(label)), name=pid or ""))
        if not items: lv.append(ListItem(Label(Text("pick a project on the left", style=muted)), disabled=True))

    def card(self, c, prev):
        """a conversation card: grouped by author, results/tasks/deploys as one coloured line"""
        t = time.strftime("%H:%M", time.localtime(c["ts"]))
        typ, who = c["type"], c["from"]
        if typ == "system": return Text(f"  — {c['text']}", style=f"italic {self.c('text-muted')}")
        if typ in ("result", "deploy", "task"):
            st = c.get("status", "")
            good = st in ("completed", "live", "done"); bad = st in ("failed", "stalled", "blocked")
            col = self.c("success" if good else "error" if bad else "warning")
            icon = "✓" if good else "✗" if bad else "…"
            first, _, rest = c["text"].partition("\n")
            first = __import__("re").sub(r"^\s*[✓✗…↻⟲]\s*", "", first)                       # the card has its own icon
            first = __import__("re").sub(r"^\[worker (\S+) (\w+)\]", r"\1 \2", first)
            out = Text.assemble((f"  {icon} ", f"bold {col}"), (first, col), (f"   {t}", self.c("text-muted")))
            if rest: out.append("\n" + "\n".join("     " + l for l in rest.splitlines()[:6]), style=self.c("text-muted"))
            return out
        same = prev is not None and prev.get("from") == who and prev.get("type") in ("msg", "reply") and c["ts"] - prev["ts"] < 300
        col = self.c("accent" if who == "you" else "secondary" if who == "suna" else "primary")
        body = Text("\n".join("  " + l for l in c["text"].splitlines()) or "  ")
        if typ == "privilege": body.stylize(f"bold {self.c('warning')}")
        body.highlight_regex(r"@[\w-]+", f"bold {self.c('accent')}")
        if same: return body
        return Text.assemble(("\n" if prev else "", ""), (who, f"bold {col}"), (f"  {t}" + (f"  → {c['to']}" if c.get("to") not in ("all", "you", "suna", None) else ""), self.c("text-muted")), "\n", body)

    # ---------------- navigation
    def switch(self, ch):
        if ch == self.channel: return
        self.channel = ch; self._last.pop(ch, None); self._seen.pop(ch, None)
        self.query_one("#conv", RichLog).clear(); self._act_sig = None; self.term_close()
        name = "#main" if ch == crew.GENERAL else "#deploy" if ch == crew.DEPLOY else f"@{crew.alias_of(ch)}"
        self.query_one("#input", Input).placeholder = (f"to {name}" + (" (wakes it)" if ch not in SPECIAL else "")
                                                       + " · /help · Ctrl+X menu · Ctrl+P find")
        self.reload()

    @on(ListView.Highlighted, "#projects")
    def _hl(self, e):
        if e.item is not None and e.item.name: self.switch(e.item.name)

    @on(ListView.Selected, "#projects")
    def _sel(self, e):
        self.screen.add_class("reading"); self.query_one("#input").focus()

    def action_move(self, step):
        if isinstance(self.screen, AgentScreen): self.screen.back()
        ch = getattr(self, "_chans", [crew.GENERAL])
        i = (ch.index(self.channel) + step) % len(ch) if self.channel in ch else 0
        self.switch(ch[i])

    def action_jump(self, i):
        if isinstance(self.screen, AgentScreen): self.screen.back()
        ch = getattr(self, "_chans", [])
        if i < len(ch): self.switch(ch[i])

    def on_key(self, e):
        if self.screen is not self.screen_stack[0]: return
        if self.focused is self.query_one("#term") and self.term_pid:        # the split terminal: keys go to the agent
            e.stop(); e.prevent_default()
            if e.key in LEAVE_TYPING: return self.query_one("#input").focus()
            if e.key == "escape":
                if self._esc: self._esc.stop(); self._esc = None; return self.query_one("#input").focus()
                self._esc = self.set_timer(0.4, self._send_esc); return
            if self._esc: self._esc.stop(); self._send_esc()
            send_key(self._term_proj, self.term_pid, e); self.set_timer(0.05, self.refresh_term); return
        if e.key == "escape":
            e.stop(); self.screen.remove_class("reading"); self.query_one("#projects").focus()

    def _send_esc(self):
        self._esc = None
        if self.term_pid: core.run_tmux(self._term_proj, "send-keys", "-t", self.term_pid, "Escape")

    # ---------------- the split terminal
    def term_open(self, project, pid, title):
        self.term_pid, self._term_proj = pid, project
        v = self.query_one("#term", PaneView); v.pid = pid
        self.query_one("#termbar", Static).update(Text.assemble((f" {title} ", "bold"), "  typing goes to it · Esc Esc or Ctrl+X back · Ctrl+X f full screen · Ctrl+X x close"))
        self.query_one("#termpanel").add_class("show"); v.focus(); self.refresh_term()

    def term_close(self):
        self.term_pid = None
        try: self.query_one("#termpanel").remove_class("show")
        except Exception: pass

    def refresh_term(self):
        if self.term_pid: self._capture(self._term_proj, self.term_pid)

    @work(thread=True, exclusive=True, group="term")
    def _capture(self, p, pid):
        raw = core.run_tmux(p, "capture-pane", "-p", "-e", "-t", pid).stdout
        if raw: self.call_from_thread(self.query_one("#term", PaneView).show, raw)

    @on(ListView.Selected, "#activity")
    def _act_sel(self, e):
        pid = e.item.name
        if pid and self.channel not in SPECIAL:
            item = next((x for x in self._act_items if x[2] == pid), None)
            self.term_open(self.channel, pid, (item[1].split("\n")[0][2:].split("  ")[0] if item else pid))
        elif not pid: self.notify("the leader is asleep: write to it to wake it")

    # ---------------- actions (Ctrl+X menu, palette)
    @work
    async def action_leader(self):
        a = await self.push_screen_wait(LeaderMenu())
        if not a: return
        if a.startswith("jump:"): return self.action_jump(int(a[5:]))
        getattr(self, f"do_{a}")()

    def do_term_leader(self):
        ld = (self.act or {}).get("leader") or {}
        if ld.get("pane"): return self.term_open(self.channel, ld["pane"], f"@{self.act['alias']}")
        self.notify("no leader running here: write to it to wake it", severity="warning")
    def do_terminals(self): self.action_terminals()
    def do_term_full(self):
        if self.term_pid: self.push_screen(AgentScreen(self._term_proj, self.term_pid, "terminal"))
        else: self.do_term_leader(); self.call_after_refresh(lambda: self.term_pid and self.push_screen(AgentScreen(self._term_proj, self.term_pid, "terminal")))
    def do_term_close(self): self.term_close(); self.query_one("#input").focus()
    def do_worker(self): self._ask_send("Start a worker for…", "/worker ")
    def do_task(self): self._ask_send("New task…", "/task ")
    def do_wake(self): self._send(self.channel, "/wake")
    def do_sleep(self): self._send(self.channel, "/sleep")
    def do_approvals(self): self.action_approvals()
    def do_deploy_log(self): self._send(self.channel, "/log")
    def do_clear(self):
        self._last[self.channel] = time.time(); self.query_one("#conv", RichLog).clear(); self.notify("cleared (history kept)")
    def do_palette(self): self.action_command_palette()
    def do_help(self): self.action_help()

    @work
    async def _ask_send(self, title, prefix):
        if self.channel in SPECIAL and prefix == "/worker ": return self.notify("pick a project first", severity="warning")
        t = await self.push_screen_wait(Ask(title, "describe it in one line"))
        if t: self._send(self.channel, prefix + t)

    def action_help(self): self.push_screen(Reader("keys", KEYS_TEXT, end=False))

    @work
    async def action_terminals(self):
        projs = [self.channel] if self.channel not in SPECIAL else [r["project"] for r in self.rows]
        rows = []
        for p in projs:
            a = crew.activity(p)
            if a["leader"].get("pane"): rows.append((p, a["leader"]["pane"], f"@{a['alias']}", f"#{a['alias']:<9} @{a['alias']:<12} leader  {a['leader']['state']}"))
            for w in a["workers"]: rows.append((p, w["pane"], w["name"], f"#{a['alias']:<9} {w['name']:<13} worker  {w['state']}  {w['model'].split(':')[-1]}"))
            for x in a["terminals"]: rows.append((p, x["pane"], x["name"], f"#{a['alias']:<9} {x['name']:<13} {x['cmd']}"))
        if not rows: return self.notify("no terminals open (write to a leader to wake it)")
        i = await self.push_screen_wait(Pick("Open a terminal", [r[3] for r in rows]))
        if i is not None:
            p, pid, title, _ = rows[i]
            if p != self.channel: self.switch(p)
            self.term_open(p, pid, title)

    def palette_items(self):
        items = [("#main — talk to Suna", "channel", lambda: self.switch(crew.GENERAL)),
                 ("#deploy — every deploy", "channel", lambda: self.switch(crew.DEPLOY))]
        for r in self.rows:
            items.append((f"#{r['alias']} — {r['project']} ({r['leader']})", "project", (lambda p=r["project"]: self.switch(p))))
        items += [("Open a terminal…", "F2", self.action_terminals), ("Terminal of the leader (split)", "Ctrl+X t", self.do_term_leader),
                  ("Start a worker…", "Ctrl+X w", self.do_worker), ("New task…", "Ctrl+X n", self.do_task),
                  ("Wake the leader", "Ctrl+X k", self.do_wake), ("Put the leader to sleep", "Ctrl+X s", self.do_sleep),
                  ("Approvals / allow", "Ctrl+X a", self.do_approvals), ("Last deploy log", "Ctrl+X d", self.do_deploy_log),
                  ("Clear this conversation", "Ctrl+X c", self.do_clear), ("All keys", "F1", self.action_help)]
        for th in sorted(self.available_themes):
            items.append((f"Theme: {th}", "colors", (lambda th=th: self.set_theme(th))))
        return items

    def set_theme(self, name):
        self.theme = name
        try:
            cfg = core.load_config(); cfg.setdefault("tui", {})["theme"] = name; core.save_config(cfg)
        except Exception: pass
        self._sig = self._act_sig = None; self.query_one("#conv", RichLog).clear(); self._last.pop(self.channel, None); self._seen.pop(self.channel, None)
        self.reload(); self.notify(f"theme {name} (saved)")

    # ---------------- sending
    @on(Input.Submitted, "#input")
    def send(self, e):
        t = e.value.strip(); e.input.value = ""
        if not t: return
        if t in ("/quit", "/exit"): return self.exit()
        if t in ("/help", "/keys"): return self.action_help()
        if t == "/clear": return self.do_clear()
        if t in ("/term", "/terminals"): return self.action_terminals()
        self._send(self.channel, t)

    @work(thread=True, group="send")
    def _send(self, ch, text):
        try:
            r = crew.chat(ch, text, core.HUMAN)
            if r and "\n" in r: self.call_from_thread(self.push_screen, Reader(text.split()[0], r, end=True))
            elif r: self.call_from_thread(self.notify, r)
        except Exception as ex:
            self.call_from_thread(self.notify, str(ex), severity="error")
        self.call_from_thread(self.reload)

    # ---------------- approvals
    @work
    async def action_approvals(self):
        any_ = False
        for r in core.pending_requests():
            any_ = True
            j = await self.push_screen_wait(Pick(f"[{r.get('project')}] {r.get('kind')}: {str(r.get('detail'))[:300]}", ["Deny", "Approve", "Later"]))
            if j in (0, 1): core.answer_request(r["id"], j == 1)
            if j is None or j == 2: break
        for r in crew.privileges("pending"):
            any_ = True
            j = await self.push_screen_wait(Pick(f"@{r['alias']} asks for a PRIVILEGED worker on your PC: {r['task'][:200]}"
                                                 + (f" (why: {r['why']})" if r.get("why") else ""), ["Deny", "Allow", "Later"]))
            if j in (0, 1):
                try: self.notify(crew.answer_privilege(r["id"], j == 1, core.HUMAN))
                except Exception as ex: self.notify(str(ex), severity="error")
            if j is None or j == 2: break
        if not any_: self.notify("nothing waiting for you")
        self.reload()

    # used by AgentScreen (full-screen terminal)
    def global_key(self, key):
        if key in ("ctrl+up", "ctrl+down"): return self.action_move(-1 if key == "ctrl+up" else 1)
        if isinstance(self.screen, AgentScreen): self.screen.back()

    def open_agent_screen(self, pid):
        if self.channel not in SPECIAL: self.push_screen(AgentScreen(self.channel, pid, pid))


def run():
    os.environ.setdefault("ESCDELAY", "25")
    Raid().run()
