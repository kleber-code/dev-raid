"""The terminal app (Textual), driven headless like a person: projects, the project conversation with cards, the
activity panel, the split terminal, the Ctrl+X menu, Ctrl+P, approvals, phone width. Private tmux + temp data; the crew
uses harmless commands (never a real model). Skipped without Textual (~/.raid_point/tui-venv/bin/python -m unittest tests.test_tui)."""
import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import asyncio, os, shutil, subprocess, sys, tempfile, time, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401  (own temp home, before raidpoint)
from raidpoint import core, crew   # noqa: E402

try:
    import textual  # noqa: F401
    from raidpoint import tui_v2, tui_app
except ModuleNotFoundError:
    tui_v2 = None


@unittest.skipIf(tui_v2 is None or not shutil.which("tmux"), "needs Textual and tmux")
class TUI(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="devraid-tui-"))
        names = ("TMUX", "PROJ", "CFG", "DATA", "TEAMDIR", "TASKDIR", "LIVE", "EVENTS", "REQDIR", "MEMDIR", "BRIEFING_DIR",
                 "PLAN_FILE", "load_config", "save_config")
        saved = {k: getattr(core, k) for k in names}; cs = (crew.CREWDIR, crew.ROSTER, crew.LOCKS, crew.PRIV)
        self.addCleanup(lambda: ([setattr(core, k, v) for k, v in saved.items()],
                                 [setattr(crew, k, v) for k, v in zip(("CREWDIR", "ROSTER", "LOCKS", "PRIV"), cs)]))
        core.TMUX = ["tmux", "-L", f"devraid-test-tui-{os.getpid()}-{id(self)}", "-f", "/dev/null"]
        core.PROJ = self.tmp / "projects.json"; core.CFG = self.tmp; core.DATA = self.tmp; core.PLAN_FILE = self.tmp / "plan.json"
        for k, sub in (("TEAMDIR", "team"), ("TASKDIR", "tasks"), ("REQDIR", "req"), ("MEMDIR", "memory"), ("BRIEFING_DIR", "briefing")):
            d = self.tmp / sub; d.mkdir(); setattr(core, k, d)
        core.LIVE = self.tmp / "live.json"; core.EVENTS = self.tmp / "ev.jsonl"
        crew.CREWDIR = self.tmp / "crew"; crew.ROSTER = self.tmp / "crew.json"; crew.LOCKS = self.tmp / "locks.json"
        crew.PRIV = crew.CREWDIR / "privileges.json"
        self.conf = {"crew": {"leader": ["cmd:cat"], "worker": ["cmd:cat"], "thinker": ["cmd:echo"]}}
        core.load_config = lambda: self.conf; core.save_config = lambda c: None
        (self.tmp / ".raid-presets-added").touch(); (self.tmp / ".opencode-replaces-aider").touch()
        core.save_agents([{"name": "Sleeper", "cmd": "sleep 300"}, {"name": "Shell", "cmd": ""}])
        self.dir = str(self.tmp / "work"); os.mkdir(self.dir)
        core.update_projects(lambda db: (db.__setitem__("alpha", {"dir": self.dir}), db.__setitem__("beta", {"dir": self.dir})))
        subprocess.run(core.TMUX + ["new-session", "-d", "-s", core.sess("alpha"), "-c", self.dir, "cat"], check=True)
        self.addCleanup(lambda: subprocess.run(core.TMUX + ["kill-server"], capture_output=True))
        crew.set_alias("al", "alpha")
        core.team_post("alpha", "w-x", crew.LEADER, "[worker w-x completed]\nbranch: agent/x-1", kind="result")
        core.team_post("_general", "luna", "human", "good morning from Luna")

    def run_app(self, steps, size=(130, 34)):
        async def go():
            app = tui_v2.Raid()
            async with app.run_test(size=size) as pilot:
                await pilot.pause(0.8)
                await steps(app, pilot)
        asyncio.run(go())

    async def until(self, pilot, cond, secs=8):
        for _ in range(int(secs / 0.2)):
            await pilot.pause(0.2)
            if cond(): return True
        return cond()

    def conv(self, app): return "\n".join(l.text for l in app.query_one("#conv").lines)

    async def menu(self, pilot, key):
        await pilot.press("ctrl+x"); await pilot.pause(0.3); await pilot.press(key); await pilot.pause(0.6)

    def test_main_then_a_project_conversation_with_cards_and_activity(self):
        async def steps(app, pilot):
            self.assertIs(app.focused, app.query_one("#input"))
            self.assertTrue(await self.until(pilot, lambda: "good morning from Luna" in self.conv(app)))
            await self.menu(pilot, "3"); self.assertEqual(app.channel, "alpha")          # Ctrl+X 3: the 3rd entry
            self.assertTrue(await self.until(pilot, lambda: "w-x completed" in self.conv(app)))   # result card, cleaned
            self.assertTrue(await self.until(pilot, lambda: any(i[1] == "@al" for i in getattr(app, "_act_items", []))))   # nicklist
            self.assertTrue(await self.until(pilot, lambda: "[3:#al]" in str(app.query_one("#status").render())))      # status bar
        self.run_app(steps)

    def test_alt_a_jumps_to_the_buffer_with_news(self):
        async def steps(app, pilot):
            self.assertEqual(app.channel, crew.GENERAL)
            self.assertTrue(await self.until(pilot, lambda: any(n == 3 for n, _ in app._hotlist(app.rows))))   # alpha has a result
            await pilot.press("alt+a"); await pilot.pause(0.6); self.assertEqual(app.channel, "alpha")
        self.run_app(steps)

    def test_typing_to_the_leader_wakes_it_and_the_split_terminal(self):
        async def steps(app, pilot):
            await self.menu(pilot, "3")
            await pilot.press(*"please fix the login", "enter")
            self.assertTrue(await self.until(pilot, lambda: crew.inbox("alpha") and crew.inbox("alpha")[-1]["status"] == "delivered", 12))
            self.assertTrue(await self.until(pilot, lambda: (app.act.get("leader") or {}).get("pane")))
            await self.menu(pilot, "t")                                                   # Ctrl+X t: leader terminal, split
            self.assertTrue(app.query_one("#termpanel").has_class("show")); self.assertIs(app.focused, app.query_one("#term"))
            await pilot.press(*"hello-split", "enter"); await pilot.pause(0.8)
            self.assertIn("hello-split", core.pane_text("alpha", app.term_pid))            # typing goes to the agent
            await pilot.press("escape", "escape"); await pilot.pause(0.3)
            self.assertIs(app.focused, app.query_one("#input"))                            # Esc Esc: back to the message box
            await self.menu(pilot, "x"); self.assertFalse(app.query_one("#termpanel").has_class("show"))
        self.run_app(steps)

    def test_palette_has_projects_actions_and_themes(self):
        async def steps(app, pilot):
            labels = [i[0] for i in app.palette_items()]
            self.assertTrue(any(l.startswith("#al") for l in labels)); self.assertIn("Open a terminal…", labels)
            self.assertTrue(any(l.startswith("Theme: ") for l in labels))
            app.set_theme("nord"); await pilot.pause(0.3); self.assertEqual(app.theme, "nord")
        self.run_app(steps)

    def test_f2_terminals_and_full_screen(self):
        async def steps(app, pilot):
            await self.menu(pilot, "3"); await pilot.pause(0.5)
            await pilot.press("f2"); await pilot.pause(0.5); self.assertIsInstance(app.screen, tui_app.Pick)
            await pilot.press("enter"); await pilot.pause(0.6)
            self.assertTrue(app.query_one("#termpanel").has_class("show"))
            await self.menu(pilot, "f"); self.assertIsInstance(app.screen, tui_app.AgentScreen)
            await pilot.press("escape", "escape"); await pilot.pause(0.4)
            self.assertNotIsInstance(app.screen, tui_app.AgentScreen)
        self.run_app(steps)

    def test_approvals_from_the_menu(self):
        crew.request_privilege("alpha", "rename mod files", "my PC folder")
        async def steps(app, pilot):
            self.assertTrue(await self.until(pilot, lambda: app.query_one("#banner").has_class("show")))
            await self.menu(pilot, "a"); await pilot.press("down", "enter"); await pilot.pause(0.6)
            self.assertEqual(crew.privileges()[0]["status"], "allowed")
        self.run_app(steps)

    def test_f10_menu_arrows_only_move_and_esc_closes_the_split(self):
        async def steps(app, pilot):
            await pilot.press("f10"); await pilot.pause(0.3); self.assertIsInstance(app.screen, tui_v2.LeaderMenu)
            await pilot.press("escape"); await pilot.pause(0.2)
            app.query_one("#projects").focus(); await pilot.pause(0.2)
            await pilot.press("down", "down"); await pilot.pause(0.4)
            self.assertEqual(app.channel, crew.GENERAL)                                   # moving does not open
            await pilot.press("enter"); await pilot.pause(0.6); self.assertNotEqual(app.channel, crew.GENERAL)
            await self.menu(pilot, "3"); await pilot.press("f2"); await pilot.pause(0.5); await pilot.press("enter"); await pilot.pause(0.6)
            self.assertTrue(app.query_one("#termpanel").has_class("show"))
            await pilot.press("escape", "escape"); await pilot.pause(0.3)                   # back to the message box
            self.assertTrue(app.query_one("#termpanel").has_class("show"))
            await pilot.press("escape"); await pilot.pause(0.3)                             # and Esc closes it
            self.assertFalse(app.query_one("#termpanel").has_class("show"))
        self.run_app(steps)

    def test_phone_width_drill_down(self):
        async def steps(app, pilot):
            self.assertTrue(app.screen.has_class("compact"))
            await pilot.press("escape"); await pilot.pause(0.2); self.assertIs(app.focused, app.query_one("#projects"))
            await pilot.press("enter"); await pilot.pause(0.3)
            self.assertTrue(app.screen.has_class("reading")); self.assertIs(app.focused, app.query_one("#input"))
        self.run_app(steps, size=(60, 26))


if __name__ == "__main__":
    unittest.main()
