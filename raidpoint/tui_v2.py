"""/dev/raid in the terminal, redesigned around the daily loop: talk to a project's leader -> watch it work -> review the
result -> merge/deploy. Projects on the left, the project's conversation in the middle (results, tasks and deploys are
cards inside it), what is happening now on the right, a live terminal split under the conversation.

Keys you can see: Ctrl+P finds anything (projects, terminals, actions, themes); Ctrl+X opens a small menu of actions;
F1 lists every key. All the logic is crew.feed/activity/overview/chat, shared with the web app; this file only draws.
Text from agents is always plain text."""
import os, time

from rich.text import Text
from textual import events, on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.command import Hit, Hits, Provider
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Footer, Input, Label, ListItem, ListView, RichLog, Static

from . import core, crew
from .tui_app import AgentScreen, Ask, Pick, Reader, PaneView, send_key, LEAVE_TYPING

SUPERCH = {crew.super_channel(t): t for t in crew.SUPER}       # #root (the VPS as root) and #home (Kleber's PC)
SPECIAL = (crew.GENERAL, crew.DEPLOY) + tuple(SUPERCH)
LEADER_KEYS = [  # F10 menu: key, label, action
    ("t", "terminal of the leader (split)", "term_leader"), ("o", "open a terminal…", "terminals"),
    ("f", "terminal full screen", "term_full"), ("x", "close the terminal", "term_close"),
    ("w", "start a worker…", "worker"), ("n", "new task…", "task"), ("k", "wake the leader", "wake"),
    ("s", "put the leader to sleep", "sleep"), ("a", "approvals / allow", "approvals"), ("d", "last deploy log", "deploy_log"),
    ("c", "clear this conversation", "clear"), ("p", "palette (find anything)", "palette"), ("h", "all keys", "help"),
]
KEYS_TEXT = """KEYS

  Ctrl+P          find anything: projects, terminals, actions, themes
  F10 or Ctrl+X   the action menu (shows its keys)
  Alt+↑ / Alt+↓   previous / next buffer (also Alt+←/→, F5/F6)   Ctrl+X 1..9  jump to buffer N
  Alt+A           jump to the next buffer with news ([Act: ...] in the status bar)
  Tab             message box → activity → projects
  Enter (activity) open that leader / worker / terminal in the split panel
  In a terminal   everything you type goes to the agent · Esc Esc or Ctrl+X back
  F1              this help                        Ctrl+Q    quit

MESSAGE BOX

  text            to this project's leader (it wakes up) · in #main: to Luna
  @alias text     wake / talk to any leader        @luna text  the master
  /task /worker /stop /steer /think /allow /deny /redeploy /log /clear /help
  /more           the folded (long) messages of this channel, in full"""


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
    #projects { width: 20; background: $background; border-right: solid $panel-lighten-2; scrollbar-size-vertical: 0; }
    #projects > ListItem { padding: 0 1; height: 1; background: $background; }
    #projects > ListItem.--highlight { background: $background; }
    #projects:focus > ListItem.--highlight { background: $panel; }
    #center { width: 1fr; }
    #banner { height: 1; background: $warning; color: $background; text-style: bold; padding: 0 1; display: none; }
    #banner.show { display: block; }
    #conv { height: 1fr; background: $background; border: none; padding: 0 1; scrollbar-size-vertical: 1; }
    #termpanel { height: 50%; display: none; border-top: hkey $accent; }
    #termpanel.show { display: block; }
    #termbar { height: 1; background: $panel; color: $text-muted; padding: 0 1; }
    #term { height: 1fr; border: none; padding: 0 1; background: $background; }
    #status { height: 1; background: $panel; color: $text; padding: 0 1; }
    #input { height: 1; border: none; padding: 0 1; background: $background; }
    #input:focus { border: none; background: $background; }
    #activity { width: 22; background: $background; border-left: solid $panel-lighten-2; scrollbar-size-vertical: 0; }
    #activity > ListItem { padding: 0 1; height: 1; background: $background; }
    #activity > ListItem.--highlight { background: $background; }
    #activity:focus > ListItem.--highlight { background: $panel; }
    Footer { display: none; }
    Screen.compact #activity { display: none; }
    Screen.compact #projects { width: 100%; border-right: none; }
    Screen.compact #center { display: none; }
    Screen.compact.reading #projects { display: none; }
    Screen.compact.reading #center { display: block; }
    """
    BINDINGS = [
        Binding("ctrl+x", "leader", "menu", priority=True),
        Binding("f10", "leader", show=False, priority=True),
        Binding("alt+up", "move(-1)", "prev project", priority=True),
        Binding("alt+down", "move(1)", "next project", priority=True),
        Binding("alt+left", "move(-1)", show=False, priority=True),
        Binding("alt+right", "move(1)", show=False, priority=True),
        Binding("f5", "move(-1)", show=False, priority=True),
        Binding("f6", "move(1)", show=False, priority=True),
        Binding("alt+a", "next_active", "next active", priority=True),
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
        self._viewed = {}; self._hot = {}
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
                yield Static(id="status")
                yield Input(id="input", placeholder="type to talk · @alias · /help · F10 menu · Ctrl+P find · F1 keys")
            yield ListView(id="activity")
        yield Footer()

    def on_mount(self):
        self._start = time.time() - 3600                      # news from the last hour counts as unread at start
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
        self._supers = {x["channel"]: x for x in crew.supers()}
        for special in SPECIAL:
            last = core.team_read(special, limit=1)
            rows_last = last[-1] if last else None
            self._hot.setdefault("_special", {})[special] = (rows_last["ts"], rows_last["from"]) if rows_last else (0, "")
        new = crew.feed(ch, since=self._last.get(ch, 0), limit=300 if self._last.get(ch) else 60)   # first paint: the recent part
        act = crew.activity(ch) if ch not in SPECIAL else {}
        reqs = len(core.pending_requests()) + len(crew.privileges("pending"))
        plan = core.plan_status() or {}
        self.call_from_thread(self._apply, seq, ch, rows, new, act, reqs, plan)

    def _apply(self, seq, ch, rows, new, act, reqs, plan):
        if seq < self._painted or ch != self.channel: return
        self._painted = seq; self.rows = rows; self.act = act
        # title bar: the topic of the buffer (WeeChat)
        if ch == crew.GENERAL: topic = "you, Luna and every leader · type to talk to Luna · @alias wakes a leader"
        elif ch == crew.DEPLOY: topic = "every deploy of every app · /redeploy @x · /log @x"
        elif ch in SUPERCH:
            x = getattr(self, "_supers", {}).get(ch, {})
            topic = (f"{x.get('what', '')} · machine {x.get('node') or '?'} {'online' if x.get('online') else 'OFFLINE'} · "
                     + ({"running": "session running — type to talk to it", "allowed": "starting…", "pending": "waiting for your /allow"}
                        .get(x.get("session"), "no session — type what it should do: that starts it for 60 min")))
        else:
            topic = f"{ch}" + (f" · app {act['app']}" if act.get("app") else "") + " · type to talk to its leader (it wakes up)"
        self.query_one("#bar", Static).update(Text.assemble((f"#{self._bufname(ch)} ", f"bold {self.c('accent')}"), (topic, "")))
        # status bar (WeeChat): [time] [n:#buffer] [leader] [tasks] [Act: ...] [plan]
        pl = " ".join(f"{lbl}:{plan[k]['used_percentage']:.0f}%" for k, lbl in (("five_hour", "5h"), ("seven_day", "7d"))
                      if isinstance(plan.get(k), dict) and plan[k].get("used_percentage") is not None)
        idx = (self._chans.index(ch) + 1) if ch in getattr(self, "_chans", []) else 0
        seg = [Text.assemble(("[", "dim"), time.strftime("%H:%M"), ("] ", "dim")),
               Text.assemble(("[", "dim"), (f"{idx}:", ""), (f"#{self._bufname(ch)}", f"bold {self.c('accent')}"), ("] ", "dim"))]
        if act:
            ld = act.get("leader", {})
            seg.append(Text.assemble(("[", "dim"), (f"@{act['alias']} ", "bold"), ({"none": "asleep", None: "asleep"}.get(ld.get("state"), ld.get("state")), self.c({"working": "warning", "idle": "success"}.get(ld.get("state"), "text-muted"))),
                                     (f"·{ld['model'].split(':')[-1]}" if ld.get("model") else "", "dim"), ("] ", "dim")))
            if act.get("tasks"): seg.append(Text.assemble(("[", "dim"), f"{len(act['tasks'])} tasks", ("] ", "dim")))
        hot = self._hotlist(rows)
        if hot:
            seg.append(Text.assemble(("[Act: ", "dim"), *[(f"{n}{',' if i < len(hot) - 1 else ''}", f"bold {self.c('accent' if hi else 'text')}") for i, (n, hi) in enumerate(hot)], ("] ", "dim")))
        if pl: seg.append(Text(f"[{pl}]", style="dim"))
        self.query_one("#status", Static).update(Text.assemble(*seg))
        self.query_one("#input", Input).placeholder = f"[#{self._bufname(ch)}]  type to talk · @alias · /help · F10 menu · Ctrl+P find · F1 keys"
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
        self._seen[ch] = prev; self._viewed[ch] = time.time()
        # activity
        self._paint_activity(act)

    def _bufname(self, ch):
        return "main" if ch == crew.GENERAL else "deploy" if ch == crew.DEPLOY else SUPERCH[ch] if ch in SUPERCH else crew.alias_of(ch)

    def _last_of(self, rows, ch):
        if ch in SPECIAL: return (self._hot.get("_special", {}).get(ch) or (0, ""))[0]
        return next((r["last_ts"] for r in rows if r["project"] == ch), 0)

    def _hotlist(self, rows):
        """buffers with news since you last looked (WeeChat's [Act: ...]): (number, is it for you?)"""
        out = []
        for i, ch in enumerate(getattr(self, "_chans", []), 1):
            if ch == self.channel: continue
            last = self._last_of(rows, ch)
            if last and last > self._viewed.get(ch, self._start):
                out.append((i, ch in SPECIAL and ch == crew.GENERAL))
        return out

    def _paint_projects(self, rows):
        sup = getattr(self, "_supers", {})
        chans = [(crew.GENERAL, "main", ""), (crew.DEPLOY, "deploy", "")] + [(r["project"], r["alias"], r["leader"]) for r in rows] + [
            (c, t, "super:" + ("working" if sup.get(c, {}).get("session") == "running" else "idle" if sup.get(c, {}).get("online") else "off"))
            for c, t in SUPERCH.items()]
        self._chans = [c for c, *_ in chans]
        unread = {c for c in self._chans if c != self.channel and self._last_of(rows, c) > self._viewed.get(c, self._start)}
        sig = tuple((c, l, c in unread) for c, _, l in chans) + (self.channel,)
        if sig == self._sig: return
        self._sig = sig; lv = self.query_one("#projects", ListView); lv.clear()
        for i, (c, name, leader) in enumerate(chans, 1):
            cur = c == self.channel
            lv_state = leader.split(":", 1)[-1]
            mark = {"working": "◆", "idle": "●", "asleep": "·", "off": "○"}.get(lv_state, " ") if (c not in SPECIAL or c in SUPERCH) else " "
            mcol = self.c({"working": "warning", "idle": "success", "off": "error"}.get(lv_state, "text-muted"))
            style = f"bold reverse {self.c('accent')}" if cur else (f"bold {self.c('accent')}" if c in unread else "")
            t = Text.assemble((f"{i:>2}.", "dim" if not cur else style), (mark, mcol), (f"{name}", style))
            lv.append(ListItem(Label(t), name=c))
        if self.channel in self._chans: self.call_after_refresh(lambda: setattr(lv, "index", self._chans.index(self.channel)))

    def action_next_active(self):
        """Alt+A: the next buffer with news (WeeChat)"""
        hot = self._hotlist(self.rows)
        if not hot: return self.notify("no activity elsewhere")
        self.switch(self._chans[hot[0][0] - 1])

    def _paint_activity(self, act):
        """the nick list (IRC prefixes): @leader, +workers, terminals; the open tasks are in the status bar"""
        items = []
        if act:
            ld = act["leader"]
            items.append(("lead", f"@{act['alias']}", ld["state"], ld.get("pane")))
            for w in act["workers"]: items.append(("w", f"+{w['name']}", w["state"], w["pane"]))
            for x in act["terminals"]: items.append(("t", f" {x['name']}", x["cmd"], x["pane"]))
        else:
            items = [("me", " you", "", None), ("m", "@luna", "master", None)] + [
                ("l", f"@{r['alias']}", r["leader"], None) for r in self.rows if r["leader"] in ("idle", "working")]
        sig = tuple(items)
        if sig == self._act_sig: return
        self._act_sig = sig; lv = self.query_one("#activity", ListView); lv.clear()
        self._act_items = [(k, f"{n}", pid) for k, n, _, pid in items]
        for k, nick, state, pid in items:
            col = self.c({"working": "warning", "idle": "success", "asleep": "text-muted", "master": "secondary"}.get(state, "primary" if k == "w" else "text"))
            lv.append(ListItem(Label(Text.assemble((nick[:1], f"bold {self.c('success' if nick.startswith('@') else 'warning' if nick.startswith('+') else 'text')}"),
                                                   (nick[1:18], f"bold {col}" if pid else col))), name=pid or ""))
        if not items: lv.append(ListItem(Label(Text("no one here", style="dim")), disabled=True))

    NICK_COLORS = ["#f5c2e7", "#cba6f7", "#89b4fa", "#94e2d5", "#a6e3a1", "#f9e2af", "#fab387", "#eba0ac", "#74c7ec", "#b4befe"]

    def nick_color(self, nick):
        if nick == "you": return self.c("accent")
        if nick in crew.MASTERS: return self.c("secondary")
        import hashlib
        return self.NICK_COLORS[int(hashlib.md5(nick.encode()).hexdigest(), 16) % len(self.NICK_COLORS)]

    STATUS = {"done": ("✓", "success"), "completed": ("✓", "success"), "failed": ("✗", "error"), "blocked": ("⚠", "warning"),
              "partial": ("⚠", "warning"), "need-decision": ("⚠", "warning"), "working": ("…", "primary"), "idle": ("○", "text-muted")}

    def readable(self, d):
        """a report or a worker result (crew.parse_message) as a header line with a status symbol and indented fields"""
        icon, colour = self.STATUS.get(d["status"], ("…", "warning"))
        col, ask = self.c(colour), f"bold {self.c('warning')}"
        if d["kind"] == "worker": title = f"Worker {d['worker']} {d['status']}"
        else: title = f"{d['status']}: {d['title']}" if "title" in d else d["status"]
        body = Text.assemble((f"{icon} {title}", f"bold {col}"))
        if d["kind"] == "worker":
            rows = [("", d["summary"]), ("PR", d["pr_url"]), ("Branch", d["branch"]), ("Next", d["next"])]
        else:
            rows = [("", d["body"])] + [(n, d.get(n.lower(), "")) for n in ("Did", "Next", "Need", "Ref")]
        for name, value in rows:
            if not value: continue
            body.append("\n  ")
            if name: body.append(f"{name}: ", style=ask if name == "Need" else "bold dim")
            body.append(value.replace("\n", "\n  "), style=ask if name == "Need" else "")
        if d.get("ask"): body.append(f"\n  ? {d['ask']}", style=ask)
        return body

    def card(self, c, prev):
        """one chat line, WeeChat style: time │ nick (right-aligned, coloured) │ text — wrapped text stays aligned;
        system lines, results, tasks and deploys are '--' notices"""
        import re
        from rich.table import Table
        t = time.strftime("%H:%M", time.localtime(c["ts"]))
        typ, who = c["type"], c["from"]
        g = Table.grid(padding=(0, 1), expand=True)
        g.add_column(width=5, style="dim", no_wrap=True)
        g.add_column(width=12, justify="right", no_wrap=True)
        g.add_column(width=1, style="dim", no_wrap=True)
        g.add_column(ratio=1, overflow="fold")
        if typ == "system":
            d = c.get("display") or {}
            g.add_row(t, Text("--", style="dim"), "│", Text(f"▸ {d['preview']}  (/more)" if d.get("collapsed") else c["text"], style="dim italic")); return g
        if typ == "progress":                                       # a super session at work: dimmed
            g.add_row(t, Text(who[:12], style="dim"), "│", Text(c["text"], style="dim")); return g
        d = c.get("display") or {"kind": "text"}
        if d["kind"] == "reaction":                                 # a short reply: small, under the message before it
            word = "no news" if d["word"] == "HEARTBEAT_OK" else d["word"]
            g.add_row("", "", "│", Text(f"↳ {word} {who} {d['text']}".rstrip(), style="dim italic")); return g
        if d["kind"] in ("report", "worker"):
            g.add_row(t, Text(who[:12], style=f"bold {self.nick_color(who)}"), "│", self.readable(d)); return g
        if typ in ("result", "deploy", "task"):
            st = c.get("status", "")
            good = st in ("completed", "live", "done"); bad = st in ("failed", "stalled", "blocked")
            col = self.c("success" if good else "error" if bad else "warning")
            first, _, rest = c["text"].partition("\n")
            first = re.sub(r"^\s*[✓✗…↻⟲]\s*", "", first); first = re.sub(r"^\[worker (\S+) (\w+)\]", r"\1 \2", first)
            body = Text.assemble(("✓ " if good else "✗ " if bad else "… ", f"bold {col}"), (first, col))
            if d.get("collapsed"):
                body = Text.assemble(("✓ " if good else "✗ " if bad else "… ", f"bold {col}"), (d["preview"], col), ("\n▸ /more", "dim"))
            elif rest: body.append("\n" + "\n".join(rest.splitlines()[:6]), style="dim")
            g.add_row(t, Text("--", style=f"bold {col}"), "│", body); return g
        same = prev is not None and prev.get("from") == who and prev.get("type") in ("msg", "reply") and c["ts"] - prev["ts"] < 120
        if d.get("collapsed"):
            body = Text.assemble((f"▸ {d['preview']}", ""), ("  (/more)", "dim"))
            if d.get("ask"): body.append(f"\n? {d['ask']}", style=f"bold {self.c('warning')}")
        else:
            body = Text(c["text"])
            if d.get("highlight") == "question": body.stylize(f"bold {self.c('warning')}")
        if c.get("to") not in ("all", "you", *crew.MASTERS, "human", crew.LEADER, None, f"@{self._bufname(self.channel)}"): body = Text.assemble((f"→{c['to']} ", "dim"), body)
        if typ == "privilege": body.stylize(f"bold {self.c('warning')}")
        body.highlight_regex(r"@[\w-]+", f"bold {self.c('accent')}")
        g.add_row("" if same else t, Text("" if same else who[:12], style=f"bold {self.nick_color(who)}"), "│", body)
        return g

    # ---------------- navigation
    def switch(self, ch):
        if ch == self.channel: return
        self.channel = ch; self._last.pop(ch, None); self._seen.pop(ch, None)
        self.query_one("#conv", RichLog).clear(); self._act_sig = None; self.term_close()
        name = "#main" if ch == crew.GENERAL else "#deploy" if ch == crew.DEPLOY else f"@{crew.alias_of(ch)}"
        self.query_one("#input", Input).placeholder = (f"to {name}" + (" (wakes it)" if ch not in SPECIAL else "")
                                                       + " · /help · F10 menu · Ctrl+P find")
        self.reload()

    @on(ListView.Selected, "#projects")                       # arrows only move in the list; Enter (or a click) opens
    def _sel(self, e):
        if e.item is not None and e.item.name: self.switch(e.item.name)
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
            e.stop()
            if self.term_pid: return self.term_close()                       # Esc outside the split terminal closes it
            self.screen.remove_class("reading"); self.query_one("#projects").focus()

    def _send_esc(self):
        self._esc = None
        if self.term_pid: core.run_tmux(self._term_proj, "send-keys", "-t", self.term_pid, "Escape")

    # ---------------- the split terminal
    def term_open(self, project, pid, title):
        self.term_pid, self._term_proj = pid, project
        v = self.query_one("#term", PaneView); v.pid = pid
        self.query_one("#termbar", Static).update(Text.assemble((f" {title} ", "bold"), "  typing goes to it · Esc Esc: back to the message box · Esc again (or click here): close · F10 f: full screen"))
        self.query_one("#termpanel").add_class("show"); v.focus(); self.refresh_term()

    @on(events.Click, "#termbar")
    def _termbar_click(self, e): self.term_close(); self.query_one("#input").focus()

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

    # ---------------- actions (F10 menu, palette)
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
    def do_more(self):
        """the last folded messages in full (the conversation shows their first line)"""
        long = [c for c in crew.feed(self.channel, limit=60) if c["display"].get("collapsed")]
        if not long: return self.notify("no folded messages here")
        text = "\n\n".join(f"── {c['from']}  {time.strftime('%H:%M', time.localtime(c['ts']))}\n{c['text']}" for c in long[-10:])
        self.push_screen(Reader("long messages", text, end=True))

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
        items = [("#main — talk to Luna", "channel", lambda: self.switch(crew.GENERAL)),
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
        if t == "/more": return self.do_more()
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
            j = await self.push_screen_wait(Pick((f"@{r['alias']}: approve this task? " if r.get("kind") in crew.SUPER_KINDS else f"@{r['alias']} asks for a PRIVILEGED worker on your PC: ") + r['task'][:200]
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
