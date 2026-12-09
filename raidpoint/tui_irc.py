"""/dev/raid as an IRC client (Textual): channels on the left, the conversation in the middle, people on the right.

    #main    you, Suna and every leader          #deploy  every deploy of every app
    #tasks   one board for every project (tags)  #<alias> one channel per project, its leader answers

Enter on a person opens its live terminal full screen (Esc twice comes back). All the logic is in crew.chat, shared
with the CLI and any other client; this file only draws. Text from agents is always plain text."""
import hashlib, os, time

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import DataTable, Footer, Input, Label, ListItem, ListView, RichLog, Static

from . import core, crew
from .tui_app import AgentScreen, Pick, Reader, PaneView  # noqa: F401  (PaneView: used by AgentScreen)

NICK_COLORS = ["#f5c2e7", "#cba6f7", "#89b4fa", "#94e2d5", "#a6e3a1", "#f9e2af", "#fab387", "#eba0ac", "#74c7ec", "#b4befe"]
SPECIAL = {crew.GENERAL, crew.DEPLOY, crew.TASKS}
HELP = crew.CHAT_HELP + """
  /term              every terminal of this channel (same as F2)
  /clear             empty this channel's window (the history is kept)

keys:
  F2                 terminals: leaders, workers, any agent — Enter opens it live
  Ctrl+↑ / Ctrl+↓    previous / next channel          Alt+1..9  jump to a channel
  Tab                channels → message box → people  Esc       back to the channel list
  Enter on a person  open its terminal (Esc twice comes back; Ctrl+←/→ other agent)
  PgUp / PgDn        scroll the conversation          F1        this help     /quit  leave"""


def nick_color(nick):
    if nick == "you": return "#f38ba8"
    if nick == "suna": return "#89dceb"
    return NICK_COLORS[int(hashlib.md5(nick.encode()).hexdigest(), 16) % len(NICK_COLORS)]


def fmt_message(m):
    """one channel message as an IRC line: time │ nick (right-aligned, colored) │ text, wrapped text aligned under itself"""
    from rich.table import Table
    t = time.strftime("%H:%M", time.localtime(m["ts"]))
    who = "you" if m["from"] == core.HUMAN else m["from"]
    kind = m.get("kind", "msg")
    g = Table.grid(padding=(0, 1), expand=True)
    g.add_column(width=5, style="#6c7086", no_wrap=True)
    g.add_column(width=10, justify="right", no_wrap=True)
    g.add_column(width=1, style="#45475a", no_wrap=True)
    g.add_column(ratio=1, overflow="fold")
    if kind == "crew" or who == "crew":
        g.add_row(t, Text("──", style="#45475a"), "", Text(m["text"], style="italic #7f849c")); return g
    if kind == "deploy":
        col = "#a6e3a1" if "live" in m["text"] else ("#f38ba8" if "FAILED" in m["text"] else "#f9e2af")
        g.add_row(t, Text(who[:10], style=f"bold {col}"), "│", Text(m["text"], style=col)); return g
    to = "" if m["to"] in ("all", core.HUMAN, "suna") else f"→{m['to']} "
    body = Text.assemble((to, "#7f849c"), m["text"])
    if kind == "privilege": body.stylize("bold #f9e2af")
    if kind == "result": body.stylize("#a6e3a1" if "completed" in m["text"][:40] else "#fab387")
    body.highlight_regex(r"@[\w-]+", "bold #cba6f7")
    g.add_row(t, Text(who[:10], style=f"bold {nick_color(who)}"), "│", body)
    return g


class Raid(App):
    TITLE = "/dev/raid"
    CSS = """
    Screen { background: #11111b; }
    #channels { width: 22; background: #181825; border-right: tall #1e1e2e; padding: 0 0; }
    #channels > ListItem { padding: 0 1; height: 1; background: #181825; }
    #channels > ListItem.--highlight { background: #313244; }
    #channels:focus > ListItem.--highlight { background: #45475a; }
    #channels .sep { color: #585b70; }
    #center { width: 1fr; }
    #topic { height: 1; background: #1e1e2e; color: #bac2de; padding: 0 1; }
    #banner { height: 1; background: #f9e2af; color: #11111b; text-style: bold; padding: 0 1; display: none; }
    #banner.show { display: block; }
    #log { height: 1fr; background: #11111b; border: none; padding: 0 1 1 1; scrollbar-size-vertical: 1; }
    #gap { height: 1; background: #11111b; }
    #board { height: 1fr; background: #11111b; display: none; }
    #input { dock: bottom; height: 1; border: none; padding: 0 1; background: #1e1e2e; color: #cdd6f4; }
    #input:focus { background: #313244; }
    #people { width: 26; background: #181825; border-left: tall #1e1e2e; }
    #people > ListItem { padding: 0 1; height: 1; background: #181825; }
    #people > ListItem.--highlight { background: #313244; }
    #people:focus > ListItem.--highlight { background: #45475a; }
    Screen.compact #people { display: none; }
    Screen.compact #channels { width: 100%; }
    Screen.compact #center { display: none; }
    Screen.compact.chatting #channels { display: none; }
    Screen.compact.chatting #center { display: block; }
    Footer { background: #181825; }
    """
    BINDINGS = [
        Binding("ctrl+up", "move(-1)", "prev channel", priority=True),
        Binding("ctrl+down", "move(1)", "next channel", priority=True),
        *[Binding(f"alt+{i}", f"jump({i - 1})", show=False, priority=True) for i in range(1, 10)],
        Binding("f2", "terminals", "terminals", priority=True),
        Binding("f1", "help", "help", priority=True),
        Binding("ctrl+a", "approvals", "approvals", show=False, priority=True),
    ]

    CLEARED = core.DATA / "tui-cleared.json"                    # {channel: time}: /clear hides older lines in this TUI only

    def __init__(self):
        super().__init__()
        try: self._cleared = __import__("json").loads(self.CLEARED.read_text())
        except Exception: self._cleared = {}
        self.channel = crew.GENERAL; self.channels = []; self._seen = {}; self._last = {}
        self._people = []; self._painted = 0; self._seq = 0; self.d = {"panes": []}; self._chan_sig = None

    # ---------------- layout
    def compose(self) -> ComposeResult:
        with Horizontal():
            yield ListView(id="channels")
            with Vertical(id="center"):
                yield Static(id="topic")
                yield Static(id="banner")
                yield RichLog(id="log", wrap=True, markup=False, auto_scroll=True, min_width=20)
                yield DataTable(id="board", cursor_type="row", zebra_stripes=True)
                yield Static(id="gap")
                yield Input(id="input", placeholder="message · @alias wakes a leader · /help")
            yield ListView(id="people")
        yield Footer()

    def on_mount(self):
        self.query_one("#board", DataTable).add_columns("tag", "", "task", "status", "who", "id")
        self.reload(); self.set_interval(2, self.reload)
        self.query_one("#input").focus(); self._compact()

    def _compact(self): self.screen.set_class(self.size.width < 80, "compact")
    def on_resize(self, e): self._compact()

    # ---------------- data (gathered in a thread, painted on the main thread)
    def reload(self):
        self._seq += 1; self._gather(self.channel, self._seq)

    @work(thread=True, group="gather")
    def _gather(self, ch, seq):
        projs = [p for p in core.ordered_projects() if not p.startswith("_") and not (core.load_projects().get(p) or {}).get("host")]
        chans = [crew.GENERAL, crew.DEPLOY, crew.TASKS] + projs
        unread = {}
        for c in chans:
            if c == crew.TASKS: unread[c] = 0; continue
            last = self._seen.get(c)
            msgs = core.team_read(c, since=last or 0, limit=200) if last is not None else []
            unread[c] = sum(1 for m in msgs if m["from"] != core.HUMAN)
        awake = {}
        for p in projs:
            pn = next((x for x in core.list_panes(p) if x["title"] == crew.LEADER), None) if core.sess(p) in core.alive() else None
            awake[p] = ("working" if pn["idle_s"] < 4 else "idle") if pn else ("asleep" if crew.enabled(p) else "")
        people, panes, topic = [], [], ""
        if ch in SPECIAL:
            people = [("you", "you", None), ("suna", "suna · master", None)]
            for p in projs:
                if awake.get(p) and awake[p] != "asleep": people.append((f"@{crew.alias_of(p)}", f"@{crew.alias_of(p)} {awake[p]}", p))
        else:
            panes = core.list_panes(ch) if core.sess(ch) in core.alive() else []
            members = {m["name"]: m for m in crew.members(ch)}
            people = [("you", "you", None), ("suna", "suna · master", None)]
            lead = members.get(crew.LEADER)
            lead_pane = next((x for x in panes if x["title"] == crew.LEADER), None)
            people.append((crew.LEADER, f"@{crew.alias_of(ch)} " + (awake.get(ch) or "no leader")
                           + (f" · {lead['link'].split(':')[-1]}" if lead and lead_pane else ""), lead_pane["id"] if lead_pane else None))
            for x in panes:
                if x["title"] == crew.LEADER: continue
                m = members.get(x["title"])
                label = (f"{x['title']} · {m['link'].split(':')[-1]}" if m else f"{x['title']} · {x['cmd']}")
                people.append((x["title"], label, x["id"]))
        if ch == crew.GENERAL: topic = "#main — you, Suna and every leader · type to talk to Suna · @alias wakes a leader · /help"
        elif ch == crew.DEPLOY: topic = "#deploy — every deploy of every app · /redeploy @x · /log @x · /rollback @x <id>"
        elif ch == crew.TASKS: topic = "#tasks — every project's board · /task @alias <text> · /done <id>"
        else:
            p = core.load_projects().get(ch) or {}
            g = core.git_detail_cached(core.pdir(ch), ttl=60) if os.path.isdir(core.pdir(ch) or "") else None
            bits = [f"#{crew.alias_of(ch)}", ch] + ([(g or {}).get("branch")] if (g or {}).get("branch") else [])
            bits.append(f"leader {awake.get(ch) or 'not set up (write here to start it)'}")
            if p.get("satela_app"): bits.append(f"app {p['satela_app']}")
            topic = " · ".join(bits)
        new = core.team_read(ch, since=max(self._last.get(ch, 0), self._cleared.get(ch, 0)), limit=400) if ch != crew.TASKS else []
        board = crew.all_tasks() if ch == crew.TASKS else []
        reqs = len(core.pending_requests()) + len(crew.privileges("pending"))
        self.call_from_thread(self._apply, seq, ch, chans, unread, awake, people, new, board, topic, reqs, panes)

    def _apply(self, seq, ch, chans, unread, awake, people, new, board, topic, reqs, panes):
        if seq < self._painted or ch != self.channel: return
        self._painted = seq
        self.d = {"panes": panes}
        # channels
        sig = (tuple(chans), tuple(sorted(unread.items())), tuple(sorted(awake.items())))
        if sig != self._chan_sig:
            self._chan_sig = sig; lv = self.query_one("#channels", ListView); idx = chans.index(ch) if ch in chans else 0
            lv.clear(); self.channels = chans
            for i, c in enumerate(chans):
                if i == 3: pass
                name = crew.channel_name(c); n = unread.get(c, 0)
                dot = ""
                if c not in SPECIAL: dot = {"working": "◆ ", "idle": "● ", "asleep": "○ "}.get(awake.get(c, ""), "  ")
                label = Text.assemble((dot, "#a6e3a1" if awake.get(c) in ("idle", "working") else "#585b70"),
                                      ("# ", "#585b70"), (name, "bold" if n else ""),
                                      (f" {n}" if n else "", "bold #f38ba8" if c == crew.DEPLOY else "bold #cba6f7"))
                lv.append(ListItem(Label(label), name=c))
            self.call_after_refresh(lambda: setattr(lv, "index", idx))
        # topic, banner
        self.query_one("#topic", Static).update(Text(topic))
        b = self.query_one("#banner", Static)
        if reqs: b.update(f" {reqs} waiting for you — Ctrl+A (or /allow @alias for a privileged worker) "); b.add_class("show")
        else: b.remove_class("show")
        # conversation or board
        log, table = self.query_one("#log", RichLog), self.query_one("#board", DataTable)
        was_hidden = not log.display
        log.display, table.display = ch != crew.TASKS, ch == crew.TASKS
        if ch != crew.TASKS and (was_hidden or log.size.width < 30):
            self.call_after_refresh(self.reload); new = []          # draw once the log has its real width (not 20 columns)
        for m in new:
            log.write(fmt_message(m)); self._last[ch] = m["ts"]
        self._seen[ch] = self._last.get(ch, time.time())
        if ch == crew.TASKS:
            table.clear()
            col = {"todo": "", "doing": "#f9e2af", "done": "#a6e3a1", "blocked": "#f38ba8"}
            ic = {"todo": "·", "doing": "…", "done": "✓", "blocked": "!"}
            for t in board[:300]:
                table.add_row(Text(f"@{t['tag']}", style="bold #cba6f7"), Text(ic.get(t["status"], "?"), style=col.get(t["status"], "")),
                              Text(t["title"][:90]), Text(t["status"], style=col.get(t["status"], "")),
                              Text(t.get("owner") or t.get("by") or ""), Text(t["id"], style="#6c7086"), key=t["project"] + ":" + t["id"])
        # people
        if [p[:2] for p in people] != [p[:2] for p in self._people]:
            self._people = people; pl = self.query_one("#people", ListView); pl.clear()
            for nick, label, pid in people:
                st = "#6c7086" if ("asleep" in label or "no leader" in label) else ("#f9e2af" if "working" in label else "#a6e3a1")
                if nick in ("you", "suna"): st = nick_color(nick)
                pl.append(ListItem(Label(Text.assemble(("● " if pid or nick in ("you", "suna") or "idle" in label else "○ ", st),
                                                       (label[:24], "bold" if pid else ""))), name=nick))

    # ---------------- channel switching
    def switch(self, ch):
        if ch == self.channel: return
        self.channel = ch; self._last.pop(ch, None); self.query_one("#log", RichLog).clear(); self._people = []
        self.query_one("#input", Input).placeholder = (f"[#{crew.channel_name(ch)}] " + ("to Suna · @alias wakes a leader" if ch == crew.GENERAL
            else "/task @alias <text> · /done <id>" if ch == crew.TASKS else "note · /redeploy @x · /log @x" if ch == crew.DEPLOY
            else f"to @{crew.alias_of(ch)} (wakes it) · F2 terminals · /worker · /task · /help"))
        self.reload()

    @on(ListView.Highlighted, "#channels")
    def chan_moved(self, e):
        if e.item is not None and e.item.name: self.switch(e.item.name)

    @on(ListView.Selected, "#channels")
    def chan_enter(self, e):
        self.screen.add_class("chatting"); self.query_one("#input").focus()

    def action_move(self, step):
        if isinstance(self.screen, AgentScreen): self.screen.back()
        if not self.channels: return
        i = (self.channels.index(self.channel) + step) % len(self.channels) if self.channel in self.channels else 0
        self.query_one("#channels", ListView).index = i; self.switch(self.channels[i])

    def action_jump(self, i):
        if isinstance(self.screen, AgentScreen): self.screen.back()
        if i < len(self.channels): self.query_one("#channels", ListView).index = i; self.switch(self.channels[i])

    def on_key(self, e):                                         # Esc: the channel list (only on the main screen: inside an
        if e.key == "escape" and self.screen is self.screen_stack[0]:   # agent, Esc belongs to the agent)
            e.stop(); self.action_to_channels()

    def action_to_channels(self):
        self.screen.remove_class("chatting"); self.query_one("#channels").focus()

    def action_help(self): self.push_screen(Reader("help", HELP, end=False))

    def clear_channel(self):
        """/clear: empty this channel's window (only here; the channel keeps its history for agents and other clients)"""
        self._cleared[self.channel] = time.time(); self._last[self.channel] = time.time()
        try: core.write_json_atomic(self.CLEARED, self._cleared)
        except OSError: pass
        self.query_one("#log", RichLog).clear(); self.notify(f"#{crew.channel_name(self.channel)} cleared (history kept)")

    # ---------------- sending
    @on(Input.Submitted, "#input")
    def send(self, e):
        t = e.value.strip(); e.input.value = ""
        if not t: return
        if t in ("/quit", "/exit"): return self.exit()
        if t == "/help": return self.action_help()
        if t in ("/term", "/terminals", "/workers", "/agents"): return self.action_terminals()
        if t == "/clear": return self.clear_channel()
        self._send(self.channel, t)

    @work(thread=True, group="send")
    def _send(self, ch, text):
        try:
            r = crew.chat(ch, text, core.HUMAN)
            if r and "\n" in r: self.call_from_thread(self.push_screen, Reader(text.split()[0], r, end=True))
            elif r: self.call_from_thread(self.notify, r)
        except Exception as e:
            self.call_from_thread(self.notify, str(e), severity="error")
        self.call_from_thread(self.reload)

    # ---------------- people: open an agent's terminal
    @on(ListView.Selected, "#people")
    def person(self, e):
        p = next((x for x in self._people if x[0] == e.item.name), None)
        if not p: return
        if p[2]: return self.open_agent_screen(p[2])
        if p[0].startswith("@"):                                  # a leader seen from #main: go to its channel
            proj = crew.project_of(p[0])
            if proj in self.channels: return self.action_jump(self.channels.index(proj))
        self.notify("no terminal for this one" + (" (asleep: write in its channel to wake it)" if "asleep" in p[1] else ""))

    @work
    async def action_terminals(self):
        """F2: every agent/terminal of this channel's project (every project from #main/#deploy/#tasks) -> open it live"""
        projs = [self.channel] if self.channel not in SPECIAL else [c for c in self.channels if c not in SPECIAL]
        rows = []
        for p in projs:
            if core.sess(p) not in core.alive(): continue
            members = {m["name"]: m for m in crew.members(p)}
            for x in core.list_panes(p):
                m = members.get(x["title"]); busy = "working" if x["idle_s"] < 4 else "idle"
                kind = ("leader" if x["title"] == crew.LEADER else "worker" if x["title"].startswith(crew.WORKER_PREFIX) else x["cmd"])
                model = (m or {}).get("link", "").split(":")[-1]
                name = f"@{crew.alias_of(p)}" if x["title"] == crew.LEADER else x["title"]
                rows.append((p, x["id"], x["title"], f"#{crew.alias_of(p):<8} {name:<14} {kind:<8} {busy:<8} {model}"))
        if not rows: return self.notify("no terminals open here (write in a project channel to wake its leader)")
        i = await self.push_screen_wait(Pick("Terminals — Enter opens it live (Esc twice comes back)", [r[3] for r in rows]))
        if i is None: return
        p, pid, title, _ = rows[i]
        self.push_screen(AgentScreen(p, pid, title))

    def open_agent_screen(self, pid):
        if self.channel in SPECIAL: return
        pn = next((x for x in self.d.get("panes", []) if x["id"] == pid), None)
        self.push_screen(AgentScreen(self.channel, pid, pn["title"] if pn else pid))

    def global_key(self, key):                                    # called by AgentScreen for keys that work everywhere
        if key in ("ctrl+left", "ctrl+right"):
            pids = [p[2] for p in self._people if p[2]]
            if not pids or not isinstance(self.screen, AgentScreen): return
            cur = self.screen.pid; nxt = pids[(pids.index(cur) + (1 if key == "ctrl+right" else -1)) % len(pids)] if cur in pids else pids[0]
            self.screen.back(); self.call_after_refresh(self.open_agent_screen, nxt); return
        if key in ("ctrl+up", "ctrl+down"): return self.action_move(-1 if key == "ctrl+up" else 1)
        if isinstance(self.screen, AgentScreen): self.screen.back()

    # ---------------- approvals (agents' requests; privileged workers are answered with /allow)
    @work
    async def action_approvals(self):
        for r in core.pending_requests():
            j = await self.push_screen_wait(Pick(f"[{r.get('project')}] {r.get('kind')}: {str(r.get('detail'))[:300]}", ["Deny", "Approve", "Later"]))
            if j in (0, 1): core.answer_request(r["id"], j == 1); self.notify("approved" if j == 1 else "denied")
            if j is None or j == 2: break
        for r in crew.privileges("pending"):
            j = await self.push_screen_wait(Pick(f"@{r['alias']} asks for a PRIVILEGED worker on your PC: {r['task'][:200]}"
                                                 + (f" (why: {r['why']})" if r.get("why") else ""), ["Deny", "Allow", "Later"]))
            if j in (0, 1):
                try: self.notify(crew.answer_privilege(r["id"], j == 1, core.HUMAN))
                except Exception as e: self.notify(str(e), severity="error")
            if j is None or j == 2: break
        self.reload()


def run():
    os.environ.setdefault("ESCDELAY", "25")
    Raid().run()
