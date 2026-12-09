"""The terminal app (Textual), driven headless like a person: keys, dialogs, tables. Private tmux socket and data folder.
Skipped when Textual is not installed (it lives in ~/.raid_point/tui-venv; run: ~/.raid_point/tui-venv/bin/python -m unittest tests.test_tui)."""
import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import asyncio, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from raidpoint import core   # noqa: E402

try:
    import textual  # noqa: F401
    from raidpoint import tui_app
except ModuleNotFoundError:
    tui_app = None


@unittest.skipIf(tui_app is None or not shutil.which("tmux"), "needs Textual and tmux")
class TUI(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="devraid-tui-"))
        names = ("TMUX", "PROJ", "CFG", "DATA", "TEAMDIR", "TASKDIR", "LIVE", "EVENTS", "REQDIR", "MEMDIR", "BRIEFING_DIR", "PLAN_FILE")
        saved = {k: getattr(core, k) for k in names}
        self.addCleanup(lambda: [setattr(core, k, v) for k, v in saved.items()])
        core.TMUX = ["tmux", "-L", f"devraid-test-tui-{os.getpid()}-{id(self)}", "-f", "/dev/null"]
        core.PROJ = self.tmp / "projects.json"; core.CFG = self.tmp; core.DATA = self.tmp
        for k, sub in (("TEAMDIR", "team"), ("TASKDIR", "tasks"), ("REQDIR", "req"), ("MEMDIR", "memory"), ("BRIEFING_DIR", "briefing")):
            d = self.tmp / sub; d.mkdir(); setattr(core, k, d)
        core.LIVE = self.tmp / "live.json"; core.EVENTS = self.tmp / "ev.jsonl"; core.PLAN_FILE = self.tmp / "plan.json"
        (self.tmp / ".raid-presets-added").touch(); (self.tmp / ".opencode-replaces-aider").touch()
        core.save_agents([{"name": "Sleeper", "cmd": "sleep 300"}, {"name": "Shell", "cmd": ""}])
        self.dir = str(self.tmp / "work"); os.mkdir(self.dir)
        core.update_projects(lambda db: (db.__setitem__("alpha", {"dir": self.dir}), db.__setitem__("beta", {"dir": self.dir})))
        subprocess.run(core.TMUX + ["new-session", "-d", "-s", core.sess("alpha"), "-c", self.dir, "sleep 300"], check=True)
        self.addCleanup(lambda: subprocess.run(core.TMUX + ["kill-server"], capture_output=True))
        # never a real model in tests: the crew uses harmless commands and temporary folders
        from raidpoint import crew
        cs = (core.load_config, crew.CREWDIR, crew.ROSTER, crew.LOCKS)
        self.addCleanup(lambda: (setattr(core, "load_config", cs[0]), setattr(crew, "CREWDIR", cs[1]),
                                 setattr(crew, "ROSTER", cs[2]), setattr(crew, "LOCKS", cs[3])))
        core.load_config = lambda: {"crew": {"leader": ["cmd:cat"], "worker": ["cmd:cat"], "thinker": ["cmd:echo"]}}
        crew.CREWDIR = self.tmp / "crew"; crew.ROSTER = self.tmp / "crew.json"; crew.LOCKS = self.tmp / "locks.json"
        core.team_post("alpha", "Bob", "human", "finished the login fix")

    def run_app(self, steps, size=(120, 36)):
        async def go():
            app = tui_app.Raid()
            async with app.run_test(size=size) as pilot:
                await pilot.pause(0.6)
                await steps(app, pilot)
        asyncio.run(go())

    def test_projects_tabs_tasks_and_team(self):
        async def steps(app, pilot):
            self.assertEqual(app.proj, "alpha")
            self.assertEqual(len(app.query(tui_app.PaneView)), 1)                     # the running pane, as a live tile
            await pilot.press("2"); self.assertEqual(app.tab_id(), "tasks")
            self.assertFalse(app.check_action("new_agent", ())); self.assertTrue(app.check_action("add_task", ()))
            await pilot.press("a"); await pilot.pause()
            await pilot.press(*"fix the mobile login"); await pilot.press("enter"); await pilot.pause(0.5)
            self.assertEqual([t["title"] for t in core.task_list("alpha")], ["fix the mobile login"])
            self.assertEqual(app.query_one("#tasks-t").row_count, 1)
            await pilot.press("3"); await pilot.pause(); self.assertEqual(app.tab_id(), "team")
            log = "\n".join(str(l.text) for l in app.query_one("#teamlog").lines)
            self.assertIn("finished the login fix", log)
            await pilot.press("i"); await pilot.press(*"good job"); await pilot.press("enter"); await pilot.pause(1.0)
            self.assertTrue(any(m["text"] == "good job" for m in core.team_read("alpha")))      # to the leader, on the channel
            await pilot.press("4"); await pilot.pause()
            self.assertIn("not linked", str(app.query_one("#empty-deploys").render()))
        self.run_app(steps)

    def test_switch_project_start_it_and_open_an_agent(self):
        async def steps(app, pilot):
            await pilot.press("]"); await pilot.pause(0.5)
            self.assertEqual(app.proj, "beta"); self.assertFalse(app.d["on"])
            await pilot.press("n"); await pilot.pause(); await pilot.press("enter"); await pilot.pause()   # Sleeper
            await pilot.press("enter"); await pilot.pause()                                               # no first task
            await pilot.pause(1.0)
            self.assertTrue(app.d["on"]); self.assertIn("Sleeper", [p["title"] for p in app.d["panes"]])
        self.run_app(steps)

    def test_sidebar_tree_walks_projects_and_sections(self):
        async def steps(app, pilot):
            tree = app.query_one("#nav"); node = lambda n: app._proj_nodes[n]
            self.assertIs(app.focused, tree); self.assertEqual((app.proj, app.section), ("alpha", "agents"))
            self.assertTrue(node("alpha").is_expanded); self.assertFalse(node("beta").is_expanded)   # only the current one
            await pilot.press("down"); await pilot.pause(0.3); self.assertEqual(app.section, "tasks")
            await pilot.press("down", "down"); await pilot.pause(0.3); self.assertEqual(app.section, "deploys")
            await pilot.press("down"); await pilot.pause(0.5)                       # onto 'beta': the arrow only moves
            self.assertEqual(tree.cursor_node.data, ("proj", "beta", None))
            self.assertFalse(node("beta").is_expanded); self.assertEqual(app.proj, "alpha")
            await pilot.press("enter"); await pilot.pause(0.6)                      # Enter opens it and closes alpha
            self.assertEqual(app.proj, "beta"); self.assertTrue(node("beta").is_expanded)
            self.assertFalse(node("alpha").is_expanded)
            self.assertEqual(tree.cursor_node.data, ("sec", "beta", "deploys"))      # cursor on the same section
            await pilot.press("left"); await pilot.pause(0.3)                       # ← up to the project
            self.assertEqual(tree.cursor_node.data, ("proj", "beta", None))
            await pilot.press("left"); await pilot.pause(0.3); self.assertFalse(node("beta").is_expanded)   # ← closes it
            await pilot.press("up"); await pilot.pause(0.3)
            self.assertEqual(tree.cursor_node.data, ("proj", "alpha", None)); self.assertFalse(node("alpha").is_expanded)
            await pilot.press("right"); await pilot.pause(0.6)                      # → opens like Enter
            self.assertEqual(app.proj, "alpha"); self.assertTrue(node("alpha").is_expanded)
            await pilot.press("up", "up", "up"); await pilot.pause(0.3); self.assertEqual(app.section, "agents")
            await pilot.press("enter"); await pilot.pause(0.3)
            self.assertIsInstance(app.focused, tui_app.PaneView)                    # Enter on a section: into it
            await pilot.press("escape"); await pilot.pause(0.2); self.assertIs(app.focused, tree)   # Esc: back
            core.task_add("alpha", "write docs"); app.reload()
            for _ in range(30):                                                     # live counts in the sidebar
                await pilot.pause(0.1)
                if str(app._sec_leaves[("alpha", "tasks")].label) == "Tasks (1)": break
            self.assertEqual(str(app._sec_leaves[("alpha", "tasks")].label), "Tasks (1)")
        self.run_app(steps)

    def test_live_screen_and_typing_into_an_agent(self):
        core.run_tmux("alpha", "split-window", "-t", core.tgt("alpha"), "cat")         # an 'agent' that echoes what it gets
        async def steps(app, pilot):
            await pilot.pause(2.5)
            views = list(app.query(tui_app.PaneView)); self.assertEqual(len(views), 2)
            views[1].focus(); await pilot.pause(0.2)
            await pilot.press("t"); self.assertEqual(app._typing, views[1].pid)
            await pilot.press(*"hello-raid", "enter"); await pilot.pause(1.5)
            self.assertIn("hello-raid", str(views[1].render()))                     # what we typed, seen live
            await pilot.press("ctrl+right_square_bracket"); self.assertIsNone(app._typing)
            await pilot.press("left"); self.assertIs(app.focused, views[0])         # arrows move between screens
        self.run_app(steps)

    def test_phone_width_is_a_drill_down(self):
        async def steps(app, pilot):
            nav, main = app.query_one("#nav"), app.query_one("#main")
            self.assertTrue(app.screen.has_class("compact"))
            self.assertTrue(nav.display and nav.region.width > 40); self.assertEqual(main.region.width, 0)   # list fills the screen
            await pilot.press("enter"); await pilot.pause(0.4)                     # into Agents
            self.assertTrue(app.screen.has_class("content")); self.assertGreater(main.region.width, 40)
            await pilot.press("escape"); await pilot.pause(0.3)                    # back to the list
            self.assertFalse(app.screen.has_class("content")); self.assertIs(app.focused, nav)
        self.run_app(steps, size=(46, 30))

    def test_agent_full_screen_inside_the_tui(self):
        core.run_tmux("alpha", "split-window", "-t", core.tgt("alpha"), "printf '\\033[31mRED-TEXT\\033[0m\\n'; cat")
        async def steps(app, pilot):
            await pilot.pause(2.5)
            views = list(app.query(tui_app.PaneView)); views[1].focus(); await pilot.pause(0.2)
            await pilot.press("enter"); await pilot.pause(1.2)
            self.assertIsInstance(app.screen, tui_app.AgentScreen)                  # no tmux: a screen of the TUI
            v = app.screen.query_one("#aview")
            red = [sp for sp in v.last.spans if "red" in str(sp.style) or "color(1)" in str(sp.style)]
            self.assertTrue(red, "the agent's colors must survive")
            win = app.screen._win
            self.assertEqual(core.run_tmux("alpha", "show-window-options", "-t", win, "-v", "window-size").stdout.strip(), "manual")
            await pilot.press(*"typed-here", "enter"); await pilot.pause(0.8)
            self.assertIn("typed-here", "\n".join(l.plain for l in v.last.split("\n")))
            await pilot.press("q"); await pilot.pause(0.3)
            self.assertIsInstance(app.screen, tui_app.AgentScreen)                  # q goes to the agent, not quit
            await pilot.press("escape", "escape"); await pilot.pause(0.5)           # Esc twice: back
            self.assertNotIsInstance(app.screen, tui_app.AgentScreen)
            self.assertNotEqual(core.run_tmux("alpha", "show-window-options", "-t", win, "-v", "window-size").stdout.strip(), "manual")
        self.run_app(steps)

    def test_agent_grid_rebuilds_back_to_back(self):
        async def steps(app, pilot):                                              # crashed with DuplicateIds on the VPS
            pid = app.d["panes"][0]["id"]
            for title in ("one", "two", "three"):
                core.run_tmux("alpha", "select-pane", "-t", pid, "-T", title); app.reload(); await pilot.pause(0.15)
            await pilot.pause(0.8)
            self.assertTrue(list(app.query(tui_app.PaneView))[-1].border_title.startswith("three"))
        self.run_app(steps)

    def test_global_keys_work_everywhere(self):
        core.run_tmux("alpha", "split-window", "-t", core.tgt("alpha"), "cat")
        async def steps(app, pilot):
            await pilot.pause(2.5)
            views = list(app.query(tui_app.PaneView)); views[0].focus(); await pilot.pause(0.2)
            await pilot.press("enter"); await pilot.pause(1.0)
            first = app.screen.pid
            await pilot.press("ctrl+right"); await pilot.pause(1.2)                 # next agent, from inside an agent
            self.assertIsInstance(app.screen, tui_app.AgentScreen); self.assertNotEqual(app.screen.pid, first)
            await pilot.press("alt+t"); await pilot.pause(0.5)                      # Alt+T: back
            self.assertNotIsInstance(app.screen, tui_app.AgentScreen)
            await pilot.press("alt+2"); await pilot.pause(0.3); self.assertEqual(app.section, "tasks")
            await pilot.press("ctrl+3"); await pilot.pause(0.3); self.assertEqual(app.section, "team")
            await pilot.press("ctrl+down"); await pilot.pause(0.6); self.assertEqual(app.proj, "beta")
            await pilot.press("ctrl+up"); await pilot.pause(0.6); self.assertEqual(app.proj, "alpha")
            await pilot.press("f1"); await pilot.pause(0.3); self.assertIsInstance(app.screen, tui_app.Reader)
        self.run_app(steps)

    def test_irc_chat_wakes_the_leader(self):
        from raidpoint import crew
        saved = (core.load_config, crew.CREWDIR, crew.ROSTER, crew.LOCKS)
        self.addCleanup(lambda: (setattr(core, "load_config", saved[0]), setattr(crew, "CREWDIR", saved[1]),
                                 setattr(crew, "ROSTER", saved[2]), setattr(crew, "LOCKS", saved[3])))
        core.load_config = lambda: {"crew": {"leader": ["cmd:cat"], "worker": ["cmd:cat"]}}
        crew.CREWDIR = self.tmp / "crew"; crew.ROSTER = self.tmp / "crew.json"; crew.LOCKS = self.tmp / "locks.json"
        async def steps(app, pilot):
            tree = app.query_one("#nav")
            self.assertEqual(tree.root.children[0].data, ("sec", crew.GENERAL, "team"))          # #general on top
            await pilot.press("3"); await pilot.pause(0.3); self.assertEqual(app.section, "team")
            await pilot.press("i"); await pilot.press(*"hello leader", "enter")
            for _ in range(60):
                await pilot.pause(0.2)
                if crew.inbox("alpha") and crew.inbox("alpha")[-1]["status"] == "delivered": break
            self.assertIsNotNone(crew._leader_pane("alpha"))                                       # woken by plain text
            self.assertEqual(crew.inbox("alpha")[-1]["status"], "delivered")
            await pilot.press(*"/task ship it", "enter"); await pilot.pause(1.0)
            self.assertEqual(core.task_list("alpha")[-1]["title"], "ship it")
            app.reload(); await pilot.pause(1.0)
            self.assertIn("@alpha", str(app.query_one("#nicks").render()))                         # the nick list
        self.run_app(steps)

    def test_approvals_banner_and_answer(self):
        import json, uuid
        rid = uuid.uuid4().hex[:10]
        (core.REQDIR / f"{rid}.json").write_text(json.dumps({"id": rid, "kind": "send", "project": "alpha", "detail": "run tests",
                                                             "status": "pending", "ts": __import__("time").time()}))
        async def steps(app, pilot):
            self.assertTrue(app.query_one("#banner").has_class("show"))
            await pilot.press("A"); await pilot.pause(); await pilot.press("down"); await pilot.press("enter"); await pilot.pause()
            self.assertEqual(json.loads((core.REQDIR / f"{rid}.json").read_text())["status"], "approved")
        self.run_app(steps)


if __name__ == "__main__":
    unittest.main()
