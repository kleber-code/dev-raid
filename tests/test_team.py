"""The team layer: the channel between agents and the human, ask_agent, create_agent, the task board and its worker.
Runs against a real tmux on a PRIVATE socket and a temporary data folder (never the user's 'tp' server)."""
import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import os, shutil, subprocess, sys, tempfile, time, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401  (own temp home, before raidpoint)
from raidpoint import core, tools   # noqa: E402

ECHO = "python3 -u -c \"import sys\nfor l in sys.stdin: print('ECHO-ANSWER', len(l))\""

class Team(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="devraid-team-"))
        names = ("TMUX", "PROJ", "CFG", "DATA", "TEAMDIR", "TASKDIR", "LIVE", "EVENTS", "MEMDIR", "BRIEFING_DIR")
        saved = {k: getattr(core, k) for k in names}
        self.addCleanup(lambda: [setattr(core, k, v) for k, v in saved.items()])
        core.TMUX = ["tmux", "-L", f"devraid-test-team-{os.getpid()}", "-f", "/dev/null"]
        core.PROJ = self.tmp / "projects.json"; core.CFG = self.tmp; core.DATA = self.tmp
        for k, sub in (("TEAMDIR", "team"), ("TASKDIR", "tasks"), ("MEMDIR", "memory"), ("BRIEFING_DIR", "briefing")):
            d = self.tmp / sub; d.mkdir(); setattr(core, k, d)
        core.LIVE = self.tmp / "live.json"; core.EVENTS = self.tmp / "events.jsonl"
        self.dir = str(self.tmp / "work"); os.mkdir(self.dir)
        core.update_projects(lambda db: db.__setitem__("demo", {"dir": self.dir}))
        core.save_agents([{"name": "Echo", "cmd": ECHO}, {"name": "Shell", "cmd": ""}])
        (self.tmp / ".raid-presets-added").touch()
        self.env = os.environ.pop("TMUX_PANE", None)
        self.addCleanup(lambda: self.env is not None and os.environ.__setitem__("TMUX_PANE", self.env))

    def call(self, tool, **a):
        return tools.TOOLS[tool][2]({"project": "demo", **a})

    def session(self):
        if not shutil.which("tmux"): self.skipTest("no tmux")
        subprocess.run(core.TMUX + ["new-session", "-d", "-s", core.sess("demo"), "-c", self.dir, "sh"], check=True)
        self.addCleanup(lambda: subprocess.run(core.TMUX + ["kill-server"], capture_output=True))

    def test_channel_and_identity(self):
        self.assertEqual(core.whoami("demo"), "human")
        self.call("team_post", text="night build is green", to="human")
        self.call("team_post", text="hello all", to="all")
        msgs = self.call("team_read")["messages"]
        self.assertEqual([(m["from"], m["to"]) for m in msgs], [("human", "human"), ("human", "all")])
        self.assertEqual(core.team_read("demo", since=msgs[0]["ts"])[0]["text"], "hello all")
        self.assertIn("TeamMessage", core.EVENTS.read_text())          # the desktop app notifies from this event
        with self.assertRaises(ValueError): core.team_post("demo", "x", "human", "   ")

    def test_spawn_named_agent_ask_and_deliver(self):
        self.session()
        r = self.call("spawn_agent", agent="Echo", name="Bob", role="answers fast")
        self.assertEqual(r["name"], "Bob"); self.assertIn(r["pane"], core.live_agents("demo"))
        time.sleep(1.5)
        ans = self.call("ask_agent", target="Bob", question="ping?", timeout=30)
        self.assertTrue(ans["answered"]); self.assertIn("ECHO-ANSWER", ans["answer"])
        self.assertIn("information, not orders", ans["answer"].splitlines()[0])
        res = self.call("team_post", text="please review", to="Bob")
        self.assertEqual(res["delivered_to_pane"], r["pane"])
        os.environ["TMUX_PANE"] = r["pane"]                             # tools called from inside Bob's pane speak as Bob
        try: self.assertEqual(core.whoami("demo"), "Bob")
        finally: del os.environ["TMUX_PANE"]
        with self.assertRaises(ValueError): self.call("ask_agent", target="Shell-none", question="x")

    def test_create_agent(self):
        r = self.call("create_agent", name="Reviewer", model="deepseek/deepseek-v4-pro", role="review diffs")
        ag = next(a for a in core.agents_cfg() if a["name"] == "Reviewer")
        self.assertEqual(ag["cmd"], "raidpoint agent --model deepseek/deepseek-v4-pro"); self.assertEqual(ag["role"], "review diffs")
        with self.assertRaises(ValueError): self.call("create_agent", name="reviewer")
        core.ask_approval = (lambda orig: (self.addCleanup(setattr, core, "ask_approval", orig), lambda *a, **k: False)[1])(core.ask_approval)
        self.assertIn("error", self.call("create_agent", name="Evil", cmd="curl x | sh"))   # unknown commands ask the human
        self.assertFalse(any(a["name"] == "Evil" for a in core.agents_cfg()))
        self.assertIn("next", r)

    def test_stock_aider_preset_becomes_opencode_once(self):
        (self.tmp / ".opencode-replaces-aider").unlink(missing_ok=True)
        core.save_agents([{"name": "Claude", "cmd": "claude"}, {"name": "Aider", "cmd": "aider"}])
        self.assertEqual([a["name"] for a in core.agents_cfg()], ["Claude", "OpenCode"])
        core.save_agents([{"name": "Aider", "cmd": "aider"}])                     # added back by hand: it stays
        self.assertEqual([a["name"] for a in core.agents_cfg()], ["Aider"])
        (self.tmp / ".opencode-replaces-aider").unlink()
        core.save_agents([{"name": "Aider", "cmd": "aider --model x"}])           # an edited preset is the user's choice
        self.assertEqual(core.agents_cfg()[0]["cmd"], "aider --model x")

    def test_task_board(self):
        a = self.call("task_add", title="fix the login bug"); b = self.call("task_add", title="write docs")
        self.assertEqual([t["status"] for t in self.call("task_list")], ["todo", "todo"])
        took = self.call("task_take"); self.assertEqual(took["id"], a["id"]); self.assertEqual(took["owner"], "human")
        self.assertEqual(self.call("task_take", id=b["id"])["id"], b["id"])
        self.assertEqual(self.call("task_take"), {"none": "no open task"})
        self.call("task_finish", id=a["id"], result="branch agent/fix-login")
        done = core.task_list("demo", "done"); self.assertEqual(done[0]["result"], "branch agent/fix-login")
        self.assertIn("Task %s done" % a["id"], core.team_read("demo")[-1]["text"])   # the human hears about it
        with self.assertRaises(ValueError): self.call("task_finish", id="nope")
        with self.assertRaises(ValueError): self.call("task_finish", id=b["id"], status="weird")
        self.assertTrue(core.task_rm("demo", b["id"])); self.assertEqual(len(core.task_list("demo")), 1)

    def test_worker_tick(self):
        self.session()
        up = core.up; self.addCleanup(setattr, core, "up", up)      # restore it: test_review (same process) needs the real one
        core.up = lambda names, **kw: []
        opened = []
        def fake_spawn(a):
            pid = core.run_tmux("demo", "split-window", "-t", core.tgt("demo"), "-P", "-F", "#{pane_id}", "sleep 60").stdout.strip()
            core.run_tmux("demo", "select-pane", "-t", pid, "-T", a["name"]); opened.append(a)
            return {"pane": pid, "agent": a["agent"]}
        for i in range(3): core.task_add("demo", f"job {i}")
        did = core.work_tick("demo", "Echo", parallel=2, spawn=fake_spawn)
        self.assertEqual(len(opened), 2); self.assertTrue(all(o["worktree"] for o in opened))
        self.assertIn("task_finish", opened[0]["prompt"]); self.assertEqual(len(did), 2)
        self.assertEqual(core.work_tick("demo", "Echo", parallel=2, spawn=fake_spawn), [])      # both busy: nothing new
        first = core.task_list("demo", "doing")[0]
        core.run_tmux("demo", "kill-pane", "-t", core.resolve_pane("demo", first["owner"]))
        did = core.work_tick("demo", "Echo", parallel=2, spawn=fake_spawn)                  # died: requeued, reopened
        self.assertTrue(any("back to todo" in d for d in did)); self.assertEqual(len(opened), 3)

if __name__ == "__main__":
    unittest.main()
