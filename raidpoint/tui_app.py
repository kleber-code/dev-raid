"""The /dev/raid terminal app (Textual). Started by tui.launch(); everything it shows comes from core (same data as the
desktop app and the MCP tools). Text from agents, tasks and the PaaS is shown as plain text, never as markup."""
import os, subprocess, sys, time

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import (Button, ContentSwitcher, DataTable, Footer, Header, Input, Label, OptionList, RichLog, Static,
                             Tree)

from . import core
from .tui import WORKER

AI_CLIS = {"claude", "codex", "opencode", "agy", "gemini", "aider", "cursor-agent", "raidpoint", "devraid", "ollama"}
SECTIONS = [("agents", "Agents"), ("tasks", "Tasks"), ("team", "Chat"), ("deploys", "Deploys")]
from . import crew as _crew
GENERAL = _crew.GENERAL
ICON = {"todo": "·", "doing": "…", "done": "✓", "blocked": "!"}
STATE_STYLE = {"todo": "", "doing": "yellow", "done": "green", "blocked": "red",
               "ativa": "green", "construindo": "yellow", "falhou": "red", "substituida": "grey50"}


def _raidpoint_cmd(*args):
    return core._q([sys.executable, str(core.APP_ROOT / "bin" / "raidpoint"), *args])


# ---------------------------------------------------------------- a live agent screen
TMUX_KEYS = {**{f"f{i}": f"F{i}" for i in range(1, 13)}, "insert": "IC", "enter": "Enter", "tab": "Tab", "backspace": "BSpace", "escape": "Escape", "delete": "DC", "up": "Up",
             "down": "Down", "left": "Left", "right": "Right", "home": "Home", "end": "End", "pageup": "PPage",
             "pagedown": "NPage", "shift+tab": "BTab", "space": "Space"}
LEAVE_TYPING = ("ctrl+right_square_bracket", "ctrl+]", "alt+t")
# keys that work everywhere, even while typing into an agent (they are never sent to it)
GLOBAL_KEYS = {"ctrl+left": ("agent", -1), "ctrl+right": ("agent", 1), "ctrl+up": ("project", -1), "ctrl+down": ("project", 1),
               **{f"{m}+{i}": ("section", s) for m in ("ctrl", "alt") for i, s in enumerate(("agents", "tasks", "team", "deploys"), 1)}}
KEYS_HELP = """\
/dev/raid — keys

Anywhere (even while typing into an agent):
  Ctrl+← / Ctrl+→      previous / next agent
  Ctrl+↑ / Ctrl+↓      previous / next project
  Ctrl+1..4, Alt+1..4  Agents · Tasks · Team · Deploys
  Alt+T, Esc Esc        stop typing / back from an agent

Sidebar:
  ↑ ↓                   move (nothing opens by itself)
  Enter, click, →       open a project (closes the others) / go into a section
  ←                     up to the project / close it
  Esc                   back to the sidebar

Agents:
  Enter, double click   open the agent full screen: everything you type goes to it
  n  new agent    x  close agent    s  start the project

Tasks:  a add   w night shift on/off   d delete   Enter details
Team:   i write (start with @name to send to one agent)
Deploys: Enter log   r redeploy   b roll back   l app logs

F1 or ?  this help          q  quit (from the sidebar)
"""


class PaneView(Static, can_focus=True):
    def on_click(self, e):
        if e.chain >= 2 and not isinstance(self.screen, AgentScreen): self.app.open_agent_screen(self.pid)

    """one agent's screen, refreshed live from tmux (capture-pane, with colors). Enter: full screen; t: type into it."""
    def __init__(self, pid, title, id=None):
        # no id for grid tiles: they are found by .pid, and a rebuilt grid mounts the new tiles before the old ones are
        # gone (remove_children finishes later), so an id per pane would clash (DuplicateIds)
        super().__init__(id=id); self.pid, self.title_ = pid, title; self.border_title = title

    def show(self, raw):
        h = max(1, self.size.height); w = max(10, self.size.width)
        if (raw, h, w) == getattr(self, "_shown", None): return          # nothing changed: no redraw (cheap over SSH)
        self._shown = (raw, h, w)
        lines = raw.rstrip("\n").split("\n")
        while lines and not lines[-1].strip(): lines.pop()                # the empty bottom of a short screen
        t = Text.from_ansi("\n".join(lines[-h:])); t.no_wrap = True; t.overflow = "crop"
        self.last = t; self.update(t)


def send_key(p, pid, e):
    """one Textual key event -> the same key in the tmux pane"""
    if e.character and e.is_printable and e.key not in TMUX_KEYS:
        core.run_tmux(p, "send-keys", "-t", pid, "-l", "--", e.character)
    elif e.key in TMUX_KEYS:
        core.run_tmux(p, "send-keys", "-t", pid, TMUX_KEYS[e.key])
    elif e.key.startswith("ctrl+") and len(e.key) == 6:
        core.run_tmux(p, "send-keys", "-t", pid, "C-" + e.key[-1])
    elif e.key.startswith(("alt+", "meta+")) and e.character:
        core.run_tmux(p, "send-keys", "-t", pid, "M-" + e.key.split("+", 1)[1])


class AgentScreen(Screen):
    """one agent full screen, inside the TUI (no tmux to learn): every key goes to the agent; Esc twice, Ctrl+] or a tap
    on the top bar comes back. While open, the agent's tmux window is sized to this screen (so it redraws to fit a phone)
    and its pane zoomed; both are undone on the way out."""
    CSS = """
    AgentScreen { background: #11111b; }
    #abar { height: 1; background: $accent; color: $background; text-style: bold; padding: 0 1; }
    #aview { height: 1fr; border: none; padding: 0; background: #11111b; }
    """
    def __init__(self, project, pid, title):
        super().__init__(); self.project, self.pid, self.title_ = project, pid, title
        self._esc = None; self._win = None; self._zoomed = False

    def compose(self):
        yield Static(Text.assemble(("◀ Back", "bold"), "  Alt+T · Esc Esc · tap   ", (self.title_, "bold"),
                                   "   Ctrl+←→ other agent · F1 keys"), id="abar")
        yield PaneView(self.pid, self.title_, id="aview")

    def on_mount(self):
        info = core.run_tmux(self.project, "display-message", "-p", "-t", self.pid, "#{window_id} #{window_zoomed_flag} #{window_panes}").stdout.split()
        if len(info) == 3:
            self._win = info[0]
            if info[1] == "0" and info[2] != "1":
                core.run_tmux(self.project, "resize-pane", "-Z", "-t", self.pid); self._zoomed = True
        self.call_after_refresh(self._fit)
        self.set_interval(0.25, self.refresh_screen)
        self.query_one("#aview").focus()

    def _fit(self):
        v = self.query_one("#aview", PaneView)
        w, h = v.size.width, v.size.height
        if self._win and w > 10 and h > 3:
            core.run_tmux(self.project, "resize-window", "-t", self._win, "-x", str(w), "-y", str(h))
        self.refresh_screen()

    def on_resize(self, e): self.call_after_refresh(self._fit)

    @work(thread=True, exclusive=True, group="agent-screen")
    def refresh_screen(self):
        raw = core.run_tmux(self.project, "capture-pane", "-p", "-e", "-t", self.pid).stdout
        if self.is_attached: self.app.call_from_thread(self.query_one("#aview", PaneView).show, raw)

    def back(self):
        if self._esc: self._esc.stop(); self._esc = None
        p = self.project
        if self._zoomed and core.run_tmux(p, "display-message", "-p", "-t", self.pid, "#{window_zoomed_flag}").stdout.strip() == "1":
            core.run_tmux(p, "resize-pane", "-Z", "-t", self.pid)
        if self._win:                                              # give the window back to the other clients' size
            core.run_tmux(p, "resize-window", "-t", self._win, "-A")         # (this sets window-size to manual...)
            core.run_tmux(p, "set-window-option", "-t", self._win, "-u", "window-size")   # (...so unset it after)
        self.app.pop_screen()

    def _send_esc(self):
        self._esc = None; core.run_tmux(self.project, "send-keys", "-t", self.pid, "Escape"); self.refresh_screen()

    def on_key(self, e):
        e.stop(); e.prevent_default()
        if e.key in LEAVE_TYPING: return self.back()
        if e.key in GLOBAL_KEYS: return self.app.global_key(e.key)
        if e.key == "escape":                                      # Esc twice = back; once = Esc to the agent
            if self._esc: return self.back()
            self._esc = self.set_timer(0.4, self._send_esc); return
        if self._esc: self._esc.stop(); self._send_esc()
        send_key(self.project, self.pid, e)
        self.set_timer(0.05, self.refresh_screen)

    def on_paste(self, e):
        e.stop(); core.run_tmux(self.project, "send-keys", "-t", self.pid, "-l", "--", e.text); self.refresh_screen()

    def on_click(self, e):
        if e.widget is not None and getattr(e.widget, "id", None) == "abar": self.back()


# ---------------------------------------------------------------- dialogs
class Pick(ModalScreen):
    """choose one option; returns its index or None"""
    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]
    def __init__(self, title, options):
        super().__init__(); self.title_, self.options = title, options
    def compose(self):
        with Vertical(classes="dialog"):
            yield Label(self.title_, classes="dtitle")
            yield OptionList(*[Text(o) for o in self.options])
    @on(OptionList.OptionSelected)
    def chosen(self, e): self.dismiss(e.option_index)


class Confirm(ModalScreen):
    BINDINGS = [Binding("escape", "dismiss(False)", "No"), Binding("y", "dismiss(True)", "Yes")]
    def __init__(self, question, danger=False):
        super().__init__(); self.q, self.danger = question, danger
    def compose(self):
        with Vertical(classes="dialog"):
            yield Label(Text(self.q), classes="dtitle")
            with Horizontal(classes="buttons"):
                yield Button("No", id="no")
                yield Button("Yes", id="yes", variant="error" if self.danger else "primary")
    @on(Button.Pressed)
    def pressed(self, e): self.dismiss(e.button.id == "yes")


class Ask(ModalScreen):
    """one line of text; returns it (stripped) or None"""
    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]
    def __init__(self, title, placeholder="", allow_empty=False):
        super().__init__(); self.t, self.ph, self.allow_empty = title, placeholder, allow_empty
    def compose(self):
        with Vertical(classes="dialog"):
            yield Label(self.t, classes="dtitle")
            yield Input(placeholder=self.ph)
            yield Label("Enter to confirm · Esc to cancel", classes="hint")
    @on(Input.Submitted)
    def submitted(self, e):
        v = e.value.strip()
        if v or self.allow_empty: self.dismiss(v)


class Reader(ModalScreen):
    """long text (a deploy log, a task result): scroll, Esc/q closes"""
    BINDINGS = [Binding("escape,q", "dismiss(None)", "Close")]
    def __init__(self, title, text, end=True):
        super().__init__(); self.t, self.text, self.end = title, text, end
    def compose(self):
        with Vertical(classes="reader"):
            yield Label(Text(self.t), classes="dtitle")
            with VerticalScroll(id="rscroll"):
                yield Static(Text(self.text or "(empty)"))
            yield Label("↑↓ PgUp PgDn scroll · Esc close", classes="hint")
    def on_mount(self):
        if self.end: self.query_one("#rscroll").scroll_end(animate=False)


# ---------------------------------------------------------------- the app
class Raid(App):
    TITLE = "/dev/raid"
    CSS = """
    Screen { background: $surface; }
    #nav { width: 30; border-right: solid $primary-darken-2; background: $surface; padding: 0 1; }
    #title { height: 1; text-style: bold; margin-bottom: 1; }
    #main { padding: 0 1; }
    /* narrow terminals (a phone): the sidebar fills the screen; entering a section shows only the content (Esc goes back) */
    Screen.compact #nav { width: 100%; border-right: none; }
    Screen.compact #main { display: none; }
    Screen.compact.content #nav { display: none; }
    Screen.compact.content #main { display: block; padding: 0; }
    Screen.compact #agents-grid { grid-size: 1; }
    Screen.compact Header { display: none; }
    #info { height: 1; text-style: bold; }
    #banner { height: 1; background: $warning; color: $background; text-style: bold; display: none; }
    #banner.show { display: block; }
    #night { height: 1; margin: 0 0 1 0; }
    #empty-agents, #empty-tasks, #empty-deploys { color: $text-muted; padding: 1 0; }
    #agents-grid { layout: grid; grid-size: 2; grid-gutter: 0 1; height: 1fr; }
    PaneView { border: round $panel-lighten-2; height: 1fr; min-height: 6; padding: 0 1; background: $background; }
    PaneView:focus { border: round $accent; }
    PaneView.typing { border: heavy $warning; }
    #agents-hint { height: 1; color: $text-muted; }
    #teamlog { height: 1fr; border: none; }
    #teamin { dock: bottom; }
    #chatbox { width: 1fr; }
    #nicks { width: 30; padding: 0 1; border-left: solid $primary-darken-2; color: $text; }
    Screen.compact #nicks { display: none; }
    DataTable { height: 1fr; }
    .dialog { width: 72; max-width: 95%; height: auto; max-height: 80%; padding: 1 2; background: $panel; border: tall $primary; }
    .dialog OptionList { height: auto; max-height: 20; }
    .reader { width: 95%; height: 90%; padding: 0 1; background: $panel; border: tall $primary; }
    .dtitle { text-style: bold; margin-bottom: 1; }
    .hint { color: $text-muted; }
    .buttons { height: auto; align-horizontal: right; }
    .buttons Button { margin-left: 2; }
    Pick, Confirm, Ask, Reader { align: center middle; }
    """
    BINDINGS = [
        Binding("n", "new_agent", "New agent"),
        Binding("x", "close_agent", "Close agent"),
        Binding("t", "type", "Type into agent"),
        Binding("s", "start", "Start project"),
        Binding("a", "add_task", "Add task"),
        Binding("w", "night", "Night shift"),
        Binding("d", "del_task", "Delete task"),
        Binding("i", "write", "Message"),
        Binding("r", "redeploy", "Redeploy"),
        Binding("b", "rollback", "Roll back"),
        Binding("l", "applogs", "App logs"),
        Binding("A", "approvals", "Approvals"),
        Binding("[", "move_project(-1)", "Prev project", show=False),
        Binding("]", "move_project(1)", "Next project", show=False),
        Binding("1", "section('agents')", "Agents", show=False),
        Binding("2", "section('tasks')", "Tasks", show=False),
        Binding("3", "section('team')", "Team", show=False),
        Binding("4", "section('deploys')", "Deploys", show=False),
        Binding("f1", "keys", "Keys"),
        Binding("q", "quit", "Quit"),
    ]

    def action_keys(self): self.push_screen(Reader("keys", KEYS_HELP, end=False))
    # which actions show in the footer on which tab
    TAB_ACTIONS = {"agents": {"new_agent", "close_agent", "start", "type"}, "tasks": {"add_task", "night", "del_task"},
                   "team": {"write"}, "deploys": {"redeploy", "rollback", "applogs"}}

    def __init__(self):
        super().__init__()
        self.proj = None; self.d = {}; self._proj_sig = None
        self.deploys, self.deploys_err, self.deploys_t = {}, {}, {}
        self._team_last = 0.0
        self._rebuilding = False; self._paints = 0
        self.section = "agents"; self._proj_nodes = {}; self._sec_leaves = {}
        self._typing = None                                    # pane id the keys go to (type mode), or None
        self._tiles_sig = None
        self._expanded = None                                  # projects open in the sidebar (None: decide on the first build)

    # ---------------- layout
    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal():
            tree = Tree("projects", id="nav"); tree.show_root = False; tree.auto_expand = False
            yield tree
            with Vertical(id="main"):
                yield Static(id="info")
                yield Static(id="banner")
                with ContentSwitcher(id="sections", initial="agents"):
                    with Vertical(id="agents"):
                        yield Static("", id="empty-agents")
                        yield Container(id="agents-grid")
                        yield Static("←↑↓→ choose · Enter (or double tap) opens the agent · x close", id="agents-hint")
                    with Vertical(id="tasks"):
                        yield Static(id="night")
                        yield Static("", id="empty-tasks")
                        yield DataTable(id="tasks-t", cursor_type="row", zebra_stripes=True)
                    with Horizontal(id="team"):
                        with Vertical(id="chatbox"):
                            yield RichLog(id="teamlog", wrap=True, markup=False, auto_scroll=True)
                            yield Input(id="teamin", placeholder="i to write · text → this channel's leader · @scm · /help · Esc leaves")
                        yield Static(id="nicks")
                    with Vertical(id="deploys"):
                        yield Static("", id="empty-deploys")
                        yield DataTable(id="deploys-t", cursor_type="row", zebra_stripes=True)
        yield Footer()

    def on_mount(self):
        self.sub_title = os.uname().nodename
        self.query_one("#tasks-t").add_columns("", "Task", "Status", "Who")
        self.query_one("#deploys-t").add_columns("Version", "State", "When", "Message")
        self.reload(); self.set_interval(2, self.reload); self.set_interval(0.7, self.live)
        self.query_one("#nav").focus()
        self._compact()
        self.call_after_refresh(self.refresh_bindings)          # footer: only the current section's keys

    # ---------------- data
    def projects(self):
        db = core.load_projects()
        return [n for n in core.ordered_projects() if isinstance(db.get(n), dict) and not db[n].get("host") and not n.startswith("_")]

    def reload(self):
        """gather everything in a thread (git/CI details can take seconds) and paint it on the main thread"""
        self._seq = getattr(self, "_seq", 0) + 1
        self._gather(self.proj, self._seq)

    load_project = reload

    @work(thread=True, group="gather")
    def _gather(self, p, seq=0):
        names = self.projects(); on = core.alive()
        sig = tuple((n, core.sess(n) in on) for n in names)
        if p not in names and p != GENERAL: p = names[0] if names else None
        d = {}
        if p == GENERAL:
            d = {"on": False, "panes": [], "tasks": [], "reqs": core.pending_requests(), "app": None, "git": None,
                 "crew": [(q, _crew.alias_of(q), _crew.members(q), len(_crew.inbox(q, "queued"))) for q in names if _crew.enabled(q)]}
        elif p:
            panes = core.list_panes(p) if core.sess(p) in on else []
            live = core.live_agents(p)
            presets = {a["name"].lower() for a in core.agents_cfg() if a.get("cmd")}
            for x in panes:
                x["agent"] = x["cmd"] not in core.SHELLS and (x["id"] in live or x["title"].lower() in presets or x["cmd"] in AI_CLIS
                                                              or x["title"].startswith(core.WORKER_PREFIX) or x["title"] == WORKER)
            d = {"on": core.sess(p) in on, "panes": panes, "tasks": core.task_list(p), "reqs": core.pending_requests(),
                 "app": (core.load_projects().get(p) or {}).get("satela_app"),
                 "git": core.git_detail_cached(core.pdir(p), ttl=30) if os.path.isdir(core.pdir(p) or "") else None,
                 "crew": [(p, _crew.alias_of(p), _crew.members(p), len(_crew.inbox(p, "queued")))]}
        self.call_from_thread(self._apply, p, sig, d, core.plan_status() or {}, seq)

    def _apply(self, p, sig, d, plan, seq=0):
        if seq and seq < getattr(self, "_painted", 0): return     # an older gather finishing late: stale, drop it
        self._painted = seq
        if p != self.proj and self.proj is not None and any(n == self.proj for n, _ in sig):
            return self.reload()                            # the user switched project meanwhile: gather that one
        if sig != self._proj_sig:
            self._proj_sig = sig; self.proj = p; self._build_tree(sig)
        self.proj = p
        pl = " · ".join(f"{lbl} {plan[k]['used_percentage']:.0f}%" for k, lbl in (("five_hour", "5h"), ("seven_day", "7d"))
                        if isinstance(plan.get(k), dict) and plan[k].get("used_percentage") is not None)
        self.sub_title = os.uname().nodename + (f" · Claude {pl}" if pl else "")
        if not p:
            self.query_one("#info", Static).update("No projects yet. Add one: devraid add <name> <folder>"); return
        self.d = d; on = d["on"]
        if self._paints < 3: self._paints += 1; self.refresh_bindings()     # footer: only this tab's keys
        # info line
        if p == GENERAL:
            self.query_one("#info", Static).update(Text.assemble(("#general", "bold"), "  ·  you, Luna and every leader (@alias)"))
            self.fill_team(); return
        g = d["git"] or {}; parts = [Text(f"#{_crew.alias_of(p)}", style="bold"), Text(p)]
        if g.get("branch"): parts.append(Text(f"{g['branch']}" + (f" · {g['dirty']} changed" if g.get("dirty") else ""), style="cyan"))
        if d["app"]:
            live_r = next((r for r in self.deploys.get(d["app"]) or [] if r.get("estado") == "ativa"), None)
            parts.append(Text(f"{d['app']}: live {live_r['versao'][:7]}" if live_r else f"{d['app']}", style="green"))
        if not on: parts.append(Text("not running — press s to start", style="yellow"))
        self.query_one("#info", Static).update(Text("  ·  ").join(parts))
        # approvals
        b = self.query_one("#banner", Static)
        if d["reqs"]:
            b.update(f" {len(d['reqs'])} request(s) from agents waiting for you — press A to answer "); b.add_class("show")
        else: b.remove_class("show")
        self.fill_agents(); self.fill_tasks(); self.fill_team(); self._counts()
        if d["app"]:
            if time.time() - self.deploys_t.get(d["app"], 0) > 30:
                self.deploys_t[d["app"]] = time.time(); self.load_deploys(p, d["app"])
        self.fill_deploys()

    def _fill(self, table_id, rows, empty_id, empty_text):
        """rebuild a table keeping the selected row (by key)"""
        t = self.query_one(table_id, DataTable)
        try: cur = t.coordinate_to_cell_key(t.cursor_coordinate).row_key.value if t.row_count else None
        except Exception: cur = None
        t.clear()
        for key, cells in rows: t.add_row(*cells, key=key)
        e = self.query_one(empty_id, Static)
        e.update(empty_text if not rows else ""); e.display = not rows; t.display = bool(rows)
        if cur is not None:
            keys = [k for k, _ in rows]
            if cur in keys: t.move_cursor(row=keys.index(cur), animate=False)

    def fill_agents(self):
        d = self.d; grid = self.query_one("#agents-grid", Container)
        panes = d.get("panes", [])
        sig = (self.proj, tuple((pn["id"], pn["title"]) for pn in panes))
        e = self.query_one("#empty-agents", Static)
        msg = "No agents. Press n to open one." if d.get("on") else "This project is not running. Press s to start it, or n to open an agent."
        e.update("" if panes else msg); e.display = not panes; grid.display = bool(panes)
        self.query_one("#agents-hint").display = bool(panes)
        if sig == self._tiles_sig:
            for pn in panes:                                       # just the titles (busy/idle) may change
                for v in grid.query(PaneView):
                    if v.pid == pn["id"]: v.border_subtitle = "working" if pn["idle_s"] < 4 else ""
            return
        had_focus = isinstance(self.focused, PaneView) and self.focused.pid
        self._tiles_sig = sig; grid.remove_children()
        n = len(panes)
        grid.styles.grid_size_columns = 1 if (n == 1 or self.screen.has_class("compact")) else (2 if n <= 4 else 3)
        views = [PaneView(pn["id"], pn["title"] + ("" if pn["agent"] else f" · {pn['cmd']}")) for pn in panes]
        grid.mount_all(views)
        if had_focus:
            for v in views:
                if v.pid == had_focus: self.call_after_refresh(v.focus)
        self.live()

    def global_key(self, key):
        kind, arg = GLOBAL_KEYS[key]
        on_agent = isinstance(self.screen, AgentScreen)
        if kind == "agent":
            pids = [x["id"] for x in self.d.get("panes", [])]
            if not pids: return self.notify("no agents in this project")
            cur = self.screen.pid if on_agent else self.tile_pid()
            nxt = pids[(pids.index(cur) + arg) % len(pids)] if cur in pids else pids[0]
            if on_agent:
                self.screen.back(); self.call_after_refresh(self.open_agent_screen, nxt)
            else:
                if self.section != "agents": self.action_section("agents")
                def focus():
                    for v in self.query(PaneView):
                        if v.pid == nxt: v.focus()
                self.call_after_refresh(focus)
            return
        if on_agent: self.screen.back()
        if kind == "project": self.call_after_refresh(self.action_move_project, arg)
        else: self.call_after_refresh(self.action_section, arg)

    def open_agent_screen(self, pid):
        pn = next((x for x in self.d.get("panes", []) if x["id"] == pid), None)
        self.push_screen(AgentScreen(self.proj, pid, pn["title"] if pn else pid))

    def live(self):
        """refresh the visible agent screens (capture-pane in a thread, ~1.4 times a second)"""
        if isinstance(self.screen, AgentScreen): return
        if self.section != "agents" or not self.proj or not self.d.get("panes"): return
        self._capture(self.proj, [v.pid for v in self.query(PaneView)])

    @work(thread=True, exclusive=True, group="live")
    def _capture(self, p, pids):
        out = {pid: core.run_tmux(p, "capture-pane", "-p", "-e", "-t", pid).stdout for pid in pids}
        self.call_from_thread(self._paint, p, out)

    def _paint(self, p, out):
        if p != self.proj: return
        for v in self.query(PaneView):
            if v.pid in out: v.show(out[v.pid])

    def tile_pid(self):
        return self.focused.pid if isinstance(self.focused, PaneView) else None

    def _type(self, e):
        """type mode: every key goes to the agent's pane; Ctrl+] gives the keyboard back"""
        if e.key in LEAVE_TYPING:
            self._stop_typing(); return
        if e.key in GLOBAL_KEYS:
            self._stop_typing(); return self.global_key(e.key)
        send_key(self.proj, self._typing, e)
        self.set_timer(0.08, self.live)

    def _stop_typing(self):
        for v in self.query(PaneView): v.remove_class("typing")
        self._typing = None; self.notify("typing stopped"); self.refresh_bindings()

    def action_type(self):
        pid = self.tile_pid()
        if not pid: return self.notify("choose an agent first (arrow keys)", severity="warning")
        self._typing = pid; self.focused.add_class("typing")
        self.notify("typing into the agent — Ctrl+] to stop"); self.refresh_bindings()

    def fill_tasks(self):
        d = self.d
        night = any(pn["title"] == WORKER for pn in d["panes"])
        self.query_one("#night", Static).update(Text.assemble(("Night shift: ", "bold"),
            ("ON — agents pick up the open tasks; results arrive in Team", "green") if night else ("off — press w to start it", "grey50")))
        rows = [(t["id"], [Text(ICON.get(t["status"], "?"), style=STATE_STYLE.get(t["status"], "")), Text(t["title"]),
                           Text(t["status"], style=STATE_STYLE.get(t["status"], "")), Text(t.get("owner") or "")]) for t in d["tasks"]]
        self._fill("#tasks-t", rows, "#empty-tasks", 'No tasks. Press a to add one (e.g. "fix the mobile login").')

    def fill_team(self):
        log = self.query_one("#teamlog", RichLog)
        for m in core.team_read(self.proj, since=self._team_last, limit=300):
            t = time.strftime("%H:%M", time.localtime(m["ts"]))
            who = "you" if m["from"] == core.HUMAN else m["from"]
            color = {"you": "magenta", "crew": "grey50", "luna": "cyan", "suna": "cyan"}.get(who, "yellow" if who.startswith("w-") else "green")
            to = "" if m["to"] in ("all", core.HUMAN) else f" → {m['to']}"
            log.write(Text.assemble((f"{t} ", "grey50"), (f"<{who}>", f"bold {color}"), (to, "grey50"), " ", m["text"]))
            self._team_last = m["ts"]
        lines = [Text("PEOPLE", style="bold grey50"), Text.assemble(("● ", "magenta"), "you"), Text.assemble(("● ", "cyan"), "luna (master)"), Text("")]
        for proj, alias, members, queued in self.d.get("crew", []):
            lead = next((m for m in members if m.get("role") == "leader"), None)
            st = "asleep" if not lead or lead["state"] == "gone" else lead["state"]
            dot = {"asleep": ("○ ", "grey50"), "idle": ("● ", "green"), "working": ("● ", "yellow")}[st]
            model = (lead or {}).get("link", "").split(":")[-1] if lead and st != "asleep" else ""
            lines.append(Text.assemble(dot, (f"@{alias}", "bold"), f" {st}" + (f" · {model}" if model else "") + (f" · {queued} waiting" if queued else "")))
            for m in members:
                if m.get("role") != "worker": continue
                wd = ("● ", "yellow") if m["state"] == "working" else ("● ", "green")
                lines.append(Text.assemble("  ", wd, m["name"], (f" {m.get('link', '').split(':')[-1]}", "grey50")))
        if not self.d.get("crew"): lines.append(Text("no leader yet: write here or @alias", style="grey50"))
        self.query_one("#nicks", Static).update(Text("\n").join(lines))

    @work(thread=True, exclusive=True, group="deploys")
    def load_deploys(self, p, app):
        from . import satela
        try: self.deploys[app] = satela.releases(app, p); self.deploys_err.pop(app, None)
        except Exception as e: self.deploys_err[app] = str(e)
        self.call_from_thread(self.fill_deploys)

    def fill_deploys(self):
        app = self.d.get("app")
        if not app:
            return self._fill("#deploys-t", [], "#empty-deploys",
                              f"This project is not linked to a Satela app.\nLink it on the server: devraid satela link {self.proj} <app>")
        if self.deploys_err.get(app): return self._fill("#deploys-t", [], "#empty-deploys", self.deploys_err[app])
        rs = self.deploys.get(app)
        rows = [(r["id"], [Text(r.get("versao", "")[:7]), Text(r.get("estado", ""), style=STATE_STYLE.get(r.get("estado"), "")),
                           Text((r.get("criada_em") or "")[:16].replace("T", " ")), Text((r.get("mensagem") or "").splitlines()[0] if r.get("mensagem") else "")])
                for r in rs or []]
        self._fill("#deploys-t", rows, "#empty-deploys", "loading…" if rs is None else "No releases yet.")

    # ---------------- helpers
    def tab_id(self): return self.section

    def selected(self, table_id):
        t = self.query_one(table_id, DataTable)
        if not t.row_count: return None
        try: return t.coordinate_to_cell_key(t.cursor_coordinate).row_key.value
        except Exception: return None

    def check_action(self, action, parameters):
        for sec, acts in self.TAB_ACTIONS.items():
            if action in acts: return self.section == sec                # Textual 8: False hides the key, None only dims it
        if action == "approvals": return bool(self.d.get("reqs"))
        return True

    # ---------------- the sidebar tree: projects, each with its sections
    def _sec_label(self, name, sec, title):
        n = 0
        if name == self.proj and self.d:
            if sec == "agents": n = len([x for x in self.d.get("panes", []) if x.get("agent")])
            elif sec == "tasks": n = len([x for x in self.d.get("tasks", []) if x["status"] in ("todo", "doing")])
        return Text(f"{title} ({n})" if n else title)

    def _build_tree(self, sig):
        tree = self.query_one("#nav", Tree); self._rebuilding = True
        tree.clear(); self._proj_nodes, self._sec_leaves = {}, {}
        if self._expanded is None:                             # first look: only the current project open
            self._expanded = {self.proj} if self.proj else set()
        self._sec_leaves[(GENERAL, "team")] = tree.root.add_leaf(Text("# general", style="bold cyan"), data=("sec", GENERAL, "team"))
        for n, alive in sig:
            node = tree.root.add(Text.assemble(("● " if alive else "○ ", "green" if alive else "grey50"), n,
                                               (f"  @{_crew.alias_of(n)}" if _crew.alias_of(n) != n.lower() else "", "grey50")),
                                 data=("proj", n, None), expand=(n in self._expanded))
            self._proj_nodes[n] = node
            for sec, title in SECTIONS:
                self._sec_leaves[(n, sec)] = node.add_leaf(self._sec_label(n, sec, title), data=("sec", n, sec))
        def done():
            leaf = self._sec_leaves.get((self.proj, self.section))
            if leaf is not None: tree.move_cursor(leaf)
            self._rebuilding = False
        self.call_after_refresh(done)

    def _counts(self):
        if self.proj == GENERAL: return
        for sec, title in SECTIONS:
            leaf = self._sec_leaves.get((self.proj, sec))
            if leaf is not None: leaf.set_label(self._sec_label(self.proj, sec, title))

    def _show(self, name, sec, target=None):
        """make `name`/`sec` current. Switching project collapses the old one and expands the new one; that shifts the
        rows of the tree, so the cursor is put back on `target` (default: the section's leaf) once it has redrawn."""
        if sec and sec != self.section:
            self.section = sec; self.query_one("#sections", ContentSwitcher).current = sec
        if name != self.proj:
            self._rebuilding = True
            self.proj = name; self.d = {}; self._team_last = 0.0; self.query_one("#teamlog", RichLog).clear()
            if name not in (self._expanded or set()): self._open(name)
            def done():
                t = target if target is not None else self._sec_leaves.get((name, self.section))
                if t is not None: self.query_one("#nav", Tree).move_cursor(t)
                self._rebuilding = False
            self.call_after_refresh(done)
            self.reload()
        self.refresh_bindings()

    def _open(self, name, opened=True):
        """one project open at a time: opening one closes the others (keeps the sidebar short)"""
        node = self._proj_nodes.get(name)
        if node is None: return
        if self._expanded is None: self._expanded = set()
        if opened:
            for other, n in self._proj_nodes.items():
                if other != name and n.is_expanded: n.collapse()
            self._expanded.clear(); self._expanded.add(name); node.expand()
        else: node.collapse(); self._expanded.discard(name)

    def open_project(self, name):
        """Enter / click / → on a project: open it (closing the others), make it current, cursor on its section"""
        self._rebuilding = True
        self._open(name)
        def done():
            leaf = self._sec_leaves.get((name, self.section))
            if leaf is not None: self.query_one("#nav", Tree).move_cursor(leaf)
            self._rebuilding = False
        self.call_after_refresh(done)
        self._show(name, self.section, target=self._sec_leaves.get((name, self.section)))

    COMPACT_W = 80

    def _compact(self):
        self.screen.set_class(self.size.width < self.COMPACT_W, "compact")

    def on_resize(self, e):
        self._compact()

    def on_descendant_focus(self, e):
        """compact mode: show the content while something in it has the focus, the sidebar otherwise"""
        node, inside = e.widget, False
        while node is not None:
            if getattr(node, "id", None) == "main": inside = True; break
            node = node.parent
        self.screen.set_class(inside, "content")

    def on_key(self, e):
        nav = self.query_one("#nav", Tree)
        if self.screen is not self.screen_stack[0]: return
        if e.key in GLOBAL_KEYS:
            e.stop(); e.prevent_default(); return self.global_key(e.key)
        if e.key in ("f1", "question_mark") and not isinstance(self.focused, Input):
            e.stop(); return self.push_screen(Reader("keys", KEYS_HELP, end=False))
        if self._typing:
            e.stop(); e.prevent_default(); self._type(e); return
        if isinstance(self.focused, PaneView) and e.key in ("left", "right", "up", "down", "enter"):
            e.stop(); e.prevent_default()
            views = list(self.query(PaneView)); i = views.index(self.focused)
            cols = self.query_one("#agents-grid").styles.grid_size_columns or 1
            if e.key == "enter": return self.open_agent_screen(self.focused.pid)
            j = {"left": i - 1, "right": i + 1, "up": i - cols, "down": i + cols}[e.key]
            if e.key == "left" and i % cols == 0: return nav.focus()       # ← from the first column: back to the sidebar
            if 0 <= j < len(views): views[j].focus()
            return
        if e.key == "escape" and self.focused is not None and self.focused is not nav:
            nav.focus(); e.stop(); return                        # Esc: back to the sidebar
        if self.focused is not nav or e.key not in ("left", "right") or nav.cursor_node is None or not nav.cursor_node.data: return
        kind, name, sec = nav.cursor_node.data; e.stop()
        if e.key == "right":
            if kind == "proj": self.open_project(name)
            else: self.focus_section()                            # → on a section: into its list
        else:
            if kind == "sec": nav.move_cursor(self._proj_nodes[name])  # ← on a section: up to its project
            else: self._open(name, False)                         # ← on a project: close it

    @on(Tree.NodeExpanded, "#nav")
    @on(Tree.NodeCollapsed, "#nav")
    def nav_toggled(self, e):                                     # Space / clicks on the arrow: still one open at a time
        if e.node.data and e.node.data[0] == "proj" and self._expanded is not None and not self._rebuilding:
            if e.node.is_expanded: self._open(e.node.data[1])
            else: self._expanded.discard(e.node.data[1])

    @on(Tree.NodeHighlighted, "#nav")
    def nav_moved(self, e):
        if self._rebuilding or not e.node.data: return
        kind, name, sec = e.node.data
        if kind == "proj": return                                # the arrows only move: Enter or a click opens a project
        self._show(name, sec, target=e.node)

    @on(Tree.NodeSelected, "#nav")
    def nav_enter(self, e):
        if not e.node.data: return
        kind, name, sec = e.node.data
        if kind == "proj":                                       # Enter / click on a project: open it (or close it if open)
            if e.node.is_expanded and name == self.proj: self._open(name, False)
            else: self.open_project(name)
            return
        self.focus_section()

    def focus_section(self):
        if self.section == "agents":
            views = list(self.query(PaneView))
            if views: return views[0].focus()
            box = self.query_one("#agents"); box.can_focus = True; return box.focus()
        w = {"tasks": "#tasks-t", "team": "#teamin", "deploys": "#deploys-t"}[self.section]
        target = self.query_one(w)
        if getattr(target, "display", True): return target.focus()
        box = self.query_one(f"#{self.section}")              # nothing to focus (an empty list): the section itself,
        box.can_focus = True; box.focus()                      # so a phone still opens it and Esc comes back

    def action_section(self, sec):
        self._show(self.proj, sec)
        leaf = self._sec_leaves.get((self.proj, sec))
        if leaf is not None: self._rebuilding = True; self.query_one("#nav", Tree).move_cursor(leaf); self.call_after_refresh(setattr, self, "_rebuilding", False)

    def action_tab(self, tab): self.action_section(tab)

    def action_move_project(self, step):
        names = list(self._proj_nodes)
        if not names: return
        i = (names.index(self.proj) + step) % len(names) if self.proj in names else 0
        self._show(names[i], self.section)

    # ---------------- agents
    def attach(self, pid):
        p = self.proj; zoomed = False
        core.run_tmux(p, "select-window", "-t", pid); core.run_tmux(p, "select-pane", "-t", pid)
        flag = core.run_tmux(p, "display-message", "-p", "-t", pid, "#{window_zoomed_flag}:#{window_panes}").stdout.strip()
        if flag.startswith("0:") and not flag.endswith(":1"):
            core.run_tmux(p, "resize-pane", "-Z", "-t", pid); zoomed = True
        env = {k: v for k, v in os.environ.items() if k != "TMUX"}           # works from inside another tmux too
        with self.suspend():
            print(f"\n  /dev/raid: opening {p}. To come back: Ctrl+a then d\n", flush=True); time.sleep(0.5)
            subprocess.call(core.TMUX + ["attach-session", "-t", core.sess_t(p)], env=env)
        if zoomed and core.run_tmux(p, "display-message", "-p", "-t", pid, "#{window_zoomed_flag}").stdout.strip() == "1":
            core.run_tmux(p, "resize-pane", "-Z", "-t", pid)
        self.load_project()

    def action_start(self):
        if self.d.get("on"): return self.notify("already running")
        res = dict(core.up([self.proj])); self.notify(f"{self.proj}: {res.get(self.proj, 'started')}"); self._proj_sig = None; self.reload()

    @work
    async def action_new_agent(self):
        from . import tools
        p = self.proj; presets = core.agents_cfg()
        i = await self.push_screen_wait(Pick("Open which agent?", [a["name"] + ("" if a.get("cmd") else "  (terminal)") for a in presets]))
        if i is None: return
        ag = presets[i]
        if not self.d.get("on"): core.up([p])
        if not ag.get("cmd"):
            _, _, err = core.spawn_pane(p, "Shell"); self.notify(err or "terminal opened"); return self.load_project()
        wt = False
        if os.path.isdir(os.path.join(core.pdir(p) or "", ".git")):
            j = await self.push_screen_wait(Pick("Where should it work?", ["In its own git worktree (recommended for parallel work)", "In the project folder"]))
            if j is None: return
            wt = j == 0
        task = await self.push_screen_wait(Ask(f"First task for {ag['name']} (optional)", "e.g. review the open PR", allow_empty=True))
        if task is None: return
        r = tools.t_spawn_agent({"project": p, "agent": ag["name"], "worktree": wt, "prompt": task})
        self.notify(r.get("error") or f"{ag['name']} opened", severity="error" if r.get("error") else "information")
        self._proj_sig = None; self.reload()

    @work
    async def action_close_agent(self):
        pid = self.tile_pid()
        pn = next((x for x in self.d.get("panes", []) if x["id"] == pid), None)
        if pn and await self.push_screen_wait(Confirm(f"Close '{pn['title']}'? What it is doing stops.", danger=True)):
            core.run_tmux(self.proj, "kill-pane", "-t", pid); self.notify("closed"); self.load_project()

    # ---------------- tasks
    @work
    async def action_add_task(self):
        self.action_section("tasks")
        t = await self.push_screen_wait(Ask("New task for the agents", 'e.g. "fix the login page on mobile"'))
        if t:
            core.task_add(self.proj, t, core.HUMAN)
            night = any(pn["title"] == WORKER for pn in self.d.get("panes", []))
            self.notify("task added" + ("" if night else " — press w to start the night shift")); self.load_project()

    @on(DataTable.RowSelected, "#tasks-t")
    def task_detail(self, e):
        x = next((t for t in self.d.get("tasks", []) if t["id"] == e.row_key.value), None)
        if not x: return
        body = [x["title"], "", f"status: {x['status']}   owner: {x.get('owner') or '-'}   by: {x.get('by')}   id: {x['id']}"]
        if x.get("result"): body += ["", "RESULT", x["result"]]
        if x.get("detail"): body += ["", "DETAILS", x["detail"]]
        self.push_screen(Reader(f"task {x['id']}", "\n".join(body), end=False))

    @work
    async def action_del_task(self):
        tid = self.selected("#tasks-t")
        x = next((t for t in self.d.get("tasks", []) if t["id"] == tid), None)
        if x and await self.push_screen_wait(Confirm(f"Delete the task '{x['title'][:60]}'?")):
            core.task_rm(self.proj, tid); self.load_project()

    @work
    async def action_night(self):
        self.action_section("tasks")
        p = self.proj; pn = next((x for x in self.d.get("panes", []) if x["title"] == WORKER), None)
        if pn:
            if await self.push_screen_wait(Confirm("Stop the night shift? Agents already working keep going.")):
                core.run_tmux(p, "kill-pane", "-t", pn["id"]); self.notify("night shift stopped")
        else:
            presets = [a for a in core.agents_cfg() if a.get("cmd")]
            i = await self.push_screen_wait(Pick("Night shift: which agent does the tasks?", [a["name"] for a in presets]))
            if i is None: return
            if not self.d.get("on"): core.up([p])
            _, _, err = core.spawn_pane(p, WORKER, _raidpoint_cmd("work", p, "--agent", presets[i]["name"], "--parallel", "2"))
            self.notify(err or f"night shift ON with {presets[i]['name']}", severity="error" if err else "information")
        self._proj_sig = None; self.reload()

    # ---------------- team
    def action_write(self):
        self.action_section("team"); self.query_one("#teamin").focus()

    @on(Input.Submitted, "#teamin")
    def send(self, e):
        t = e.value.strip(); e.input.value = ""
        if t: self._chat(self.proj, t)

    @work(thread=True, group="chat")
    def _chat(self, channel, text):
        try:
            r = _crew.chat(channel, text, core.HUMAN)
            if r: self.call_from_thread(self.push_screen, Reader("help", r, end=False)) if text.strip() == "/help" \
                else self.call_from_thread(self.notify, r)
        except Exception as e:
            self.call_from_thread(self.notify, str(e), severity="error")
        self.call_from_thread(self.reload)

    # ---------------- deploys
    def _release(self):
        rid = self.selected("#deploys-t"); app = self.d.get("app")
        return app, next((r for r in self.deploys.get(app) or [] if r["id"] == rid), None)

    @on(DataTable.RowSelected, "#deploys-t")
    def deploy_log(self, e): self.show_log(self.d.get("app"), e.row_key.value)

    @work(thread=True)
    def show_log(self, app, rid):
        from . import satela
        self.call_from_thread(self.notify, "loading the deploy log…")
        try:
            info, text = satela.deploy_log(app, rid, self.proj, tail=200_000)
            self.call_from_thread(self.push_screen, Reader(f"{app} · {info.get('versao', rid)[:7]} · {info.get('estado', '')}", text))
        except Exception as e: self.call_from_thread(self.notify, str(e), severity="error")

    @work(thread=True)
    def action_applogs(self):
        from . import satela
        app = self.d.get("app")
        try:
            j = satela.call("GET", f"/apps/{app}/logs?limit=400", project=self.proj)[1]
            ls = j.get("linhas") or j.get("logs") or j.get("lines") or []
            text = "\n".join(l if isinstance(l, str) else (l.get("texto") or l.get("text") or l.get("linha") or str(l)) for l in ls)
            self.call_from_thread(self.push_screen, Reader(f"{app} · runtime logs", text))
        except Exception as e: self.call_from_thread(self.notify, str(e), severity="error")

    @work
    async def action_redeploy(self):
        from . import satela
        app = self.d.get("app")
        if app and await self.push_screen_wait(Confirm(f"Redeploy {app} now? It builds and publishes the current version.")):
            try: satela.call("POST", f"/apps/{app}/redeploy", {}, project=self.proj); self.notify("redeploy requested")
            except Exception as e: self.notify(str(e), severity="error")
            self.deploys_t[app] = 0

    @work
    async def action_rollback(self):
        from . import satela
        app, r = self._release()
        if not r: return
        if not r.get("pode_voltar_para_ela"): return self.notify("this release can't be rolled back to", severity="warning")
        if await self.push_screen_wait(Confirm(f"ROLL BACK {app} to {r.get('versao', '')[:7]}? This changes production.", danger=True)):
            try: satela.call("POST", f"/apps/{app}/rollback", {"release": r["id"]}, project=self.proj); self.notify("rollback requested")
            except Exception as e: self.notify(str(e), severity="error")
            self.deploys_t[app] = 0

    # ---------------- approvals
    @work
    async def action_approvals(self):
        for r in list(self.d.get("reqs") or []):
            j = await self.push_screen_wait(Pick(f"[{r.get('project')}] {r.get('kind')}: {str(r.get('detail'))[:300]}", ["Deny", "Approve", "Later"]))
            if j in (0, 1): core.answer_request(r["id"], j == 1); self.notify("approved" if j == 1 else "denied")
            if j is None or j == 2: break
        self.load_project()


def run():
    os.environ.setdefault("ESCDELAY", "25")
    Raid().run()
