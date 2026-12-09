"""The terminal app as an IRC client (Textual), driven headless like a person. Private tmux + temp data; the crew uses
harmless commands (never a real model). Skipped when Textual is not installed (it lives in ~/.raid_point/tui-venv:
~/.raid_point/tui-venv/bin/python -m unittest tests.test_tui)."""
import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import asyncio, json, os, shutil, subprocess, sys, tempfile, time, unittest, uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from raidpoint import core, crew   # noqa: E402

try:
    import textual  # noqa: F401
    from raidpoint import tui_irc, tui_app
except ModuleNotFoundError:
    tui_irc = None


@unittest.skipIf(tui_irc is None or not shutil.which("tmux"), "needs Textual and tmux")
class IRC(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="devraid-irc-"))
        names = ("TMUX", "PROJ", "CFG", "DATA", "TEAMDIR", "TASKDIR", "LIVE", "EVENTS", "REQDIR", "MEMDIR", "BRIEFING_DIR",
                 "PLAN_FILE", "load_config")
        saved = {k: getattr(core, k) for k in names}; cs = (crew.CREWDIR, crew.ROSTER, crew.LOCKS, crew.PRIV)
        self.addCleanup(lambda: ([setattr(core, k, v) for k, v in saved.items()],
                                 [setattr(crew, k, v) for k, v in zip(("CREWDIR", "ROSTER", "LOCKS", "PRIV"), cs)]))
        core.TMUX = ["tmux", "-L", f"devraid-test-irc-{os.getpid()}-{id(self)}", "-f", "/dev/null"]
        core.PROJ = self.tmp / "projects.json"; core.CFG = self.tmp; core.DATA = self.tmp; core.PLAN_FILE = self.tmp / "plan.json"
        for k, sub in (("TEAMDIR", "team"), ("TASKDIR", "tasks"), ("REQDIR", "req"), ("MEMDIR", "memory"), ("BRIEFING_DIR", "briefing")):
            d = self.tmp / sub; d.mkdir(); setattr(core, k, d)
        core.LIVE = self.tmp / "live.json"; core.EVENTS = self.tmp / "ev.jsonl"
        crew.CREWDIR = self.tmp / "crew"; crew.ROSTER = self.tmp / "crew.json"; crew.LOCKS = self.tmp / "locks.json"
        crew.PRIV = crew.CREWDIR / "privileges.json"
        core.load_config = lambda: {"crew": {"leader": ["cmd:cat"], "worker": ["cmd:cat"], "thinker": ["cmd:echo"]}}
        (self.tmp / ".raid-presets-added").touch(); (self.tmp / ".opencode-replaces-aider").touch()
        core.save_agents([{"name": "Sleeper", "cmd": "sleep 300"}, {"name": "Shell", "cmd": ""}])
        self.dir = str(self.tmp / "work"); os.mkdir(self.dir)
        core.update_projects(lambda db: (db.__setitem__("alpha", {"dir": self.dir}), db.__setitem__("beta", {"dir": self.dir})))
        subprocess.run(core.TMUX + ["new-session", "-d", "-s", core.sess("alpha"), "-c", self.dir, "cat"], check=True)
        self.addCleanup(lambda: subprocess.run(core.TMUX + ["kill-server"], capture_output=True))
        crew.set_alias("al", "alpha")
        core.team_post("_deploy", "barberai", "all", "✓ live  barberai 936cf79  new landing", kind="deploy")
        core.team_post("_general", "suna", "human", "good morning from Suna")

    def run_app(self, steps, size=(120, 32)):
        async def go():
            app = tui_irc.Raid()
            async with app.run_test(size=size) as pilot:
                await pilot.pause(0.8)
                await steps(app, pilot)
        asyncio.run(go())

    async def until(self, pilot, cond, secs=8):
        for _ in range(int(secs / 0.2)):
            await pilot.pause(0.2)
            if cond(): return True
        return cond()

    def log_text(self, app):
        return "\n".join(l.text for l in app.query_one("#log").lines)

    def test_channels_main_deploy_tasks_and_projects(self):
        async def steps(app, pilot):
            self.assertEqual(app.channels[:3], [crew.GENERAL, crew.DEPLOY, crew.TASKS])
            self.assertIn("alpha", app.channels); self.assertIs(app.focused, app.query_one("#input"))   # typing right away
            self.assertTrue(await self.until(pilot, lambda: "good morning from Suna" in self.log_text(app)))
            await pilot.press("ctrl+down"); self.assertEqual(app.channel, crew.DEPLOY)
            self.assertTrue(await self.until(pilot, lambda: "barberai 936cf79" in self.log_text(app)))
            await pilot.press("alt+1"); self.assertEqual(app.channel, crew.GENERAL)
        self.run_app(steps)

    def test_plain_text_in_a_project_channel_wakes_its_leader(self):
        async def steps(app, pilot):
            await pilot.press("alt+4"); self.assertEqual(app.channel, "alpha")
            await pilot.press(*"please fix the login", "enter")
            self.assertTrue(await self.until(pilot, lambda: crew.inbox("alpha") and crew.inbox("alpha")[-1]["status"] == "delivered", 12))
            self.assertTrue(await self.until(pilot, lambda: "please fix the login" in self.log_text(app)))
            self.assertTrue(await self.until(pilot, lambda: any(p[0] == crew.LEADER and p[2] for p in app._people)))   # in people
        self.run_app(steps)

    def test_clear_empties_the_window_only(self):
        async def steps(app, pilot):
            self.assertTrue(await self.until(pilot, lambda: "good morning from Suna" in self.log_text(app)))
            await pilot.press(*"/clear", "enter"); await pilot.pause(0.5)
            self.assertEqual(self.log_text(app).strip(), "")
            app.reload(); await pilot.pause(1.0)
            self.assertNotIn("good morning from Suna", self.log_text(app))                  # stays cleared
            self.assertTrue(core.team_read(crew.GENERAL))                                     # history kept
            core.team_post(crew.GENERAL, "suna", "human", "a new line")
            self.assertTrue(await self.until(pilot, lambda: "a new line" in self.log_text(app)))
        self.run_app(steps)

    def test_tasks_board_for_every_project_with_tags(self):
        async def steps(app, pilot):
            await pilot.press(*"/task @al write the docs", "enter")                 # from #main, tagged by alias
            self.assertTrue(await self.until(pilot, lambda: core.task_list("alpha")))
            await pilot.press("alt+3"); self.assertEqual(app.channel, crew.TASKS)
            board = app.query_one("#board")
            self.assertTrue(await self.until(pilot, lambda: board.row_count == 1))
            tid = core.task_list("alpha")[0]["id"]
            await pilot.press(*f"/done {tid}", "enter")
            self.assertTrue(await self.until(pilot, lambda: core.task_list("alpha")[0]["status"] == "done"))
        self.run_app(steps)

    def test_open_an_agent_from_the_people_list(self):
        async def steps(app, pilot):
            await pilot.press("alt+4"); await pilot.pause(1.5)
            people = app.query_one("#people"); people.focus()
            idx = next(i for i, p in enumerate(app._people) if p[2])                 # the running pane (cat)
            people.index = idx; await pilot.press("enter"); await pilot.pause(1.0)
            self.assertIsInstance(app.screen, tui_app.AgentScreen)
            await pilot.press(*"typed-in", "enter"); await pilot.pause(0.6)
            await pilot.press("escape", "escape"); await pilot.pause(0.5)
            self.assertNotIsInstance(app.screen, tui_app.AgentScreen)
            self.assertIn("typed-in", core.pane_text("alpha", app._people[idx][2]))
        self.run_app(steps)

    def test_f2_lists_terminals_and_opens_one_even_on_a_phone(self):
        async def steps(app, pilot):
            await pilot.press("alt+4"); await pilot.pause(0.8)
            await pilot.press("f2"); await pilot.pause(0.5)
            self.assertIsInstance(app.screen, tui_app.Pick)
            await pilot.press("enter"); await pilot.pause(1.0)
            self.assertIsInstance(app.screen, tui_app.AgentScreen)                  # the live terminal
            await pilot.press("escape", "escape"); await pilot.pause(0.4)
            await pilot.press("alt+1"); await pilot.press(*"/term", "enter"); await pilot.pause(0.5)   # from #main: every project
            self.assertIsInstance(app.screen, tui_app.Pick)
            self.assertIn("#al", str(app.screen.query_one("OptionList").get_option_at_index(0).prompt))
        self.run_app(steps, size=(50, 24))

    def test_phone_width_is_a_drill_down(self):
        async def steps(app, pilot):
            self.assertTrue(app.screen.has_class("compact"))
            await pilot.press("escape"); await pilot.pause(0.2)
            self.assertIs(app.focused, app.query_one("#channels"))
            await pilot.press("enter"); await pilot.pause(0.3)
            self.assertTrue(app.screen.has_class("chatting")); self.assertIs(app.focused, app.query_one("#input"))
        self.run_app(steps, size=(50, 24))

    def test_privilege_request_answered_from_the_banner(self):
        crew.request_privilege("alpha", "rename mod files", "my PC folder")
        async def steps(app, pilot):
            self.assertTrue(await self.until(pilot, lambda: app.query_one("#banner").has_class("show")))
            await pilot.press("ctrl+a"); await pilot.pause(0.4)
            await pilot.press("down", "enter"); await pilot.pause(0.6)               # Allow
            self.assertEqual(crew.privileges()[0]["status"], "allowed")
        self.run_app(steps)


if __name__ == "__main__":
    unittest.main()
