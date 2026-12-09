"""The crew: model chains with the rail of locks, how each link starts, the permanent leader (respawned and resumed), a
quota limit on screen -> lock + handover, workers, and `think` falling through locked providers. Private tmux + temp data;
the agents are harmless shell commands (cmd: links)."""
import json, os, shutil, subprocess, sys, tempfile, time, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from raidpoint import core, crew   # noqa: E402

class Crew(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="devraid-crew-"))
        names = ("TMUX", "PROJ", "CFG", "DATA", "TEAMDIR", "TASKDIR", "LIVE", "EVENTS", "load_config", "PLAN_FILE", "BRIEFING_DIR", "MEMDIR")
        saved = {k: getattr(core, k) for k in names}; cs = (crew.LOCKS, crew.ROSTER)
        self.addCleanup(lambda: ([setattr(core, k, v) for k, v in saved.items()], setattr(crew, "LOCKS", cs[0]), setattr(crew, "ROSTER", cs[1])))
        core.TMUX = ["tmux", "-L", f"devraid-test-crew-{os.getpid()}-{id(self)}", "-f", "/dev/null"]
        core.PROJ = self.tmp / "projects.json"; core.CFG = self.tmp; core.DATA = self.tmp; core.PLAN_FILE = self.tmp / "plan.json"
        for k, sub in (("TEAMDIR", "team"), ("TASKDIR", "tasks"), ("BRIEFING_DIR", "briefing"), ("MEMDIR", "memory")):
            d = self.tmp / sub; d.mkdir(); setattr(core, k, d)
        core.LIVE = self.tmp / "live.json"; core.EVENTS = self.tmp / "ev.jsonl"
        crew.LOCKS = self.tmp / "locks.json"; crew.ROSTER = self.tmp / "crew.json"
        self.conf = {"crew": {"leader": ["cmd:cat", "cmd:sleep 300"], "worker": ["cmd:cat"], "thinker": ["cmd:false", "cmd:echo"]}}
        core.load_config = lambda: self.conf
        self.dir = str(self.tmp / "w"); os.mkdir(self.dir)
        subprocess.run(["git", "-C", self.dir, "init", "-q"], check=True)
        subprocess.run(["git", "-C", self.dir, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "i"], check=True)
        core.update_projects(lambda db: db.__setitem__("demo", {"dir": self.dir}))
        self.addCleanup(lambda: subprocess.run(core.TMUX + ["kill-server"], capture_output=True))

    def test_chains_locks_and_commands(self):
        self.conf["crew"] = {}                                                   # the default chains
        self.assertEqual(crew.chain("leader")[0], "claude:opus"); self.assertEqual(crew.chain("worker")[0], "claude:sonnet")
        self.assertEqual(crew.command("claude:opus", resume=True), "claude --model opus --continue")
        self.conf["crew"] = {"yolo": True}
        self.assertEqual(crew.command("claude:sonnet"), "claude --model sonnet --dangerously-skip-permissions")
        self.assertEqual(crew.command("agy:gemini-4-hydrogen-high", True), "agy --model gemini-4-hydrogen-high --dangerously-skip-permissions --continue")
        self.assertEqual(crew.command("openrouter:z-ai/glm-5.3"), "raidpoint agent --model z-ai/glm-5.3 --mode yolo")
        self.conf["crew"] = {"leader": ["cmd:cat", "cmd:sleep 1"]}
        self.assertEqual(crew.pick("leader"), "cmd:cat")
        crew.lock("cmd", 600, "test")                                            # the whole provider is out
        self.assertIsNone(crew.pick("leader")); self.assertIn("locked", crew.available("cmd:cat")[1])
        crew.unlock("cmd"); self.assertEqual(crew.pick("leader"), "cmd:cat")
        self.assertFalse(crew.available("cmd:no-such-cli-xyz")[0])

    def test_claude_counts_as_out_at_97_percent(self):
        core.PLAN_FILE.write_text(json.dumps({"ts": time.time(), "five_hour": {"used_percentage": 98, "resets_at": time.time() + 3600}}))
        ok, why = crew._claude_state(); self.assertFalse(ok); self.assertIn("5h", why)
        core.PLAN_FILE.write_text(json.dumps({"ts": time.time(), "five_hour": {"used_percentage": 40, "resets_at": time.time() + 3600}}))
        self.assertTrue(crew._claude_state()[0])

    def test_permanent_leader_resumes_and_hands_over_on_quota(self):
        crew.enable("demo")
        did = crew.supervise("demo"); self.assertTrue(any("leader on cmd:cat" in d for d in did))
        self.assertEqual(crew.supervise("demo"), [])                              # running: nothing to do
        lead = next(m for m in crew.members("demo") if m["name"] == crew.LEADER)
        core.run_tmux("demo", "kill-pane", "-t", lead["pane"]); time.sleep(0.3)
        did = crew.supervise("demo"); self.assertTrue(any("resumed" in d for d in did))   # back, same model: resumed
        lead = next(m for m in crew.members("demo") if m["name"] == crew.LEADER)
        core.type_into("demo", lead["pane"], "Error: usage limit reached, try later"); time.sleep(0.5)
        did = crew.supervise("demo")
        self.assertTrue(any("cmd locked" in d for d in did)); self.assertIn("cmd", crew.locks())
        self.assertTrue(any("no model available" in d for d in did))             # every link of the chain is cmd: none left
        self.assertTrue(any("is up on" in m["text"] or "is back" in m["text"] for m in core.team_read("demo")))

    def test_agents_never_stop_at_trust_prompts_and_private_files_stay_private(self):
        home = Path(tempfile.mkdtemp()); old = os.environ.get("HOME"); os.environ["HOME"] = str(home)
        self.addCleanup(lambda: os.environ.__setitem__("HOME", old) if old else None)
        cj = home / ".claude.json"; cj.write_text("{}"); os.chmod(cj, 0o600)
        core.pretrust(self.dir, "claude --model opus --dangerously-skip-permissions")
        core.pretrust(self.dir, "agy --model x")
        self.assertTrue(json.loads(cj.read_text())["projects"][os.path.abspath(self.dir)]["hasTrustDialogAccepted"])
        self.assertEqual(os.stat(cj).st_mode & 0o777, 0o600)                         # stays owner-only
        st = json.loads((home / ".gemini/antigravity-cli/settings.json").read_text())
        self.assertIn(os.path.abspath(self.dir), st["trustedWorkspaces"])
        core.pretrust("/nonexistent/folder", "claude")                                # never raises

    def test_workers_and_think(self):
        w = crew.spawn_worker("demo", "write the docs", "docs", by="Lead")
        self.assertTrue(w["name"].startswith("w-docs")); self.assertNotEqual(w["dir"], self.dir)   # its own worktree
        self.assertEqual(next(m for m in crew.members("demo") if m["name"] == w["name"])["role"], "worker")
        core.run_tmux("demo", "kill-pane", "-t", w["pane"]); time.sleep(0.3)
        crew.enable("demo"); did = crew.supervise("demo")
        self.assertTrue(any(f"{w['name']} finished" in d for d in did))
        r = crew.think("hello there")                                            # cmd:false fails, cmd:echo answers
        self.assertEqual(r["model"], "cmd:echo"); self.assertIn("hello there", r["answer"])
        with self.assertRaises(ValueError): crew.spawn_worker("demo", "  ")

if __name__ == "__main__":
    unittest.main()
