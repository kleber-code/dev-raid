"""The crew: model chains with the rail of locks, how each link starts, the permanent leader (respawned and resumed), a
quota limit on screen -> lock + handover, workers, and `think` falling through locked providers. Private tmux + temp data;
the agents are harmless shell commands (cmd: links)."""
import re, os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import json, os, shutil, subprocess, sys, tempfile, time, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401  (own temp home, before raidpoint)
from raidpoint import core, crew   # noqa: E402

from unittest import mock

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
        cd = (crew.CREWDIR, crew.PRIV, crew.NODE_DIR, crew.NODES, crew.REVIEWS); crew.CREWDIR = self.tmp / "crew"; crew.NODES = crew.CREWDIR / "nodes.json"
        crew.REVIEWS = crew.CREWDIR / "reviews.json"
        crew.PRIV = crew.CREWDIR / "privileges.json"; crew.NODE_DIR = self.tmp / "node"
        self.addCleanup(lambda: (setattr(crew, "CREWDIR", cd[0]), setattr(crew, "PRIV", cd[1]), setattr(crew, "NODE_DIR", cd[2]), setattr(crew, "NODES", cd[3]), setattr(crew, "REVIEWS", cd[4])))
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
        self.assertEqual(crew.command("opencode:opencode/glm-5.3-flash-free"), "opencode --model opencode/glm-5.3-flash-free")
        self.conf["crew"] = {"leader": ["cmd:cat", "cmd:sleep 1"]}
        self.assertEqual(crew.pick("leader"), "cmd:cat")
        crew.lock("cmd", 600, "test")                                            # the whole provider is out
        self.assertIsNone(crew.pick("leader")); self.assertIn("locked", crew.available("cmd:cat")[1])
        crew.unlock("cmd"); self.assertEqual(crew.pick("leader"), "cmd:cat")
        self.assertFalse(crew.available("cmd:no-such-cli-xyz")[0])

    def test_kleber_chooses_the_models(self):
        from raidpoint import models
        self.conf["crew"] = {}
        self.assertEqual(models.mode(), ""); self.assertEqual(crew.chain("leader")[0], "claude:opus")
        crew.chat(crew.GENERAL, "/models sonnet")
        self.assertEqual(models.mode(), "sonnet")
        for t in models.TIERS: self.assertEqual(crew.chain(t, "demo")[0], "claude:sonnet")
        crew.chat(crew.GENERAL, "/models deepseek")
        for t_ in models.TIERS: self.assertEqual(crew.chain(t_)[:2], ["opencode:opencode/deepseek-v4.1-flash-free", "claude:sonnet"])
        crew.chat(crew.GENERAL, "/models google"); self.assertEqual(crew.chain("worker")[0], "agy:gemini-4-hydrogen-low")
        crew.chat(crew.GENERAL, "/models agy-haiku")
        self.assertEqual(crew.chain("leader")[:2], ["agy:gemini-4-hydrogen-low", "claude:sonnet"])      # agy out -> Sonnet, never Opus
        self.assertEqual(crew.chain("worker")[0], "claude:haiku")
        for t in models.TIERS: self.assertNotIn("claude:opus", crew.chain(t))
        crew.chat(crew.GENERAL, "/models @demo leader opus")                     # one project only
        self.assertEqual(crew.chain("leader", "demo")[0], "claude:opus"); self.assertEqual(crew.chain("leader")[0], "agy:gemini-4-hydrogen-low")
        self.assertEqual(models.mode(), "custom")
        for bad in ("/models turbo", "/models leader gpt", "/models @demo sonnet", "/models @nobody leader opus"):
            with self.assertRaises(ValueError): crew.chat(crew.GENERAL, bad)
        with self.assertRaises(ValueError): crew.chat(crew.GENERAL, "/models best", who="@scm")          # an agent may only look
        self.assertIn("models: custom", crew.chat(crew.GENERAL, "/models", who="@scm"))
        with mock.patch.object(crew, "is_human", return_value=False), self.assertRaises(ValueError): crew.chat("demo", "/models best")
        crew.chat("demo", "/models best"); self.assertEqual(models.load()["projects"], {})               # a mode is for everybody
        crew.chat("demo", "/models auto"); self.assertEqual(models.mode(), "")
        models._file().write_text('{"all": [1], "projects": {"demo": {"leader": 5}}, "ts": "x"}')        # a broken file = no choice
        self.assertEqual(crew.chain("leader", "demo"), crew.base_chain("leader"))

    def test_a_running_leader_moves_to_the_chosen_model_when_idle(self):
        from raidpoint import models
        self.conf["crew"] = {"leader": ["cmd:cat", "cmd:sleep 300"]}
        crew.enable("demo"); crew.ensure_leader("demo")
        pane = crew._leader_pane("demo")["id"]
        old_pid = core.run_tmux("demo", "display-message", "-p", "-t", pane, "#{pane_pid}").stdout.strip()
        self.assertFalse(crew.stale_leader("demo"))
        models.set_tier("leader", "cmd:sleep 300")
        self.assertTrue(crew.stale_leader("demo")); self.assertEqual(crew.move_if_stale("demo"), "")     # not idle long enough
        with mock.patch.object(crew, "MOVE_IDLE_S", 0):
            with mock.patch.object(core, "pane_text", return_value="x\n 2 background tasks"): self.assertEqual(crew.move_if_stale("demo"), "")
            from raidpoint import live
            with mock.patch.object(live, "state", return_value="question"): self.assertEqual(crew.move_if_stale("demo"), "")
        self.assertEqual(crew._leader_pane("demo")["id"], pane)
        crew.inbox_add("demo", "human", "hello")                                 # a message reaches it on the new model, once
        self.assertIn("cmd:sleep 300", crew.deliver("demo", settle=0.6))
        pid = core.run_tmux("demo", "display-message", "-p", "-t", crew._leader_pane("demo")["id"], "#{pane_pid}").stdout.strip()
        self.assertNotEqual(pid, old_pid); self.assertFalse(crew.stale_leader("demo"))     # (tmux may use the pane id again)
        self.assertEqual(crew.inbox("demo", "queued"), [])
        models.set_tier("leader", "cmd:cat")
        with mock.patch.object(crew, "MOVE_IDLE_S", 0):
            for _ in range(20):
                if crew.move_if_stale("demo"): break
                time.sleep(0.2)
        self.assertIsNone(crew._leader_pane("demo"))

    def test_changing_between_claude_models_keeps_the_conversation(self):
        from raidpoint import models
        self.conf["crew"] = {}
        crew._set("demo", crew.LEADER, {"role": "leader", "link": "claude:opus", "since": time.time()})
        models.set_mode("sonnet"); seen = {}
        def spawn(project, name, link, prompt, worktree, resume=False): seen.update(link=link, resume=resume); return "%9", self.dir
        with mock.patch.object(crew, "_spawn", spawn), mock.patch.object(crew, "available", return_value=(True, "")), \
             mock.patch.object(crew, "_has_conversation", return_value=True):
            crew.ensure_leader("demo"); self.assertEqual(seen, {"link": "claude:sonnet", "resume": True})
            models.set_mode("agy-sonnet"); crew.ensure_leader("demo")
            self.assertEqual(seen, {"link": "agy:gemini-4-hydrogen-low", "resume": False})

    def test_agy_is_light_and_a_model_it_dropped_is_skipped(self):
        self.conf["crew"] = {}
        for tier in crew.DEFAULT_CHAINS:
            for l in crew.chain(tier):
                if l.startswith("agy:"): self.assertRegex(l, r"^agy:gemini-4-hydrogen-(low|medium)$")
        old = crew.AGY_MODELS; crew.AGY_MODELS = self.tmp / "agy-models.json"; self.addCleanup(setattr, crew, "AGY_MODELS", old)
        with mock.patch.object(crew.shutil, "which", return_value="/usr/bin/agy"):
            self.assertTrue(crew.available("agy:gone-model")[0])                     # the list is unknown: try it
            crew.AGY_MODELS.write_text(json.dumps({"ts": time.time(), "ok": True, "ids": ["gemini-4-hydrogen-low"]}))
            self.assertTrue(crew.available("agy:gemini-4-hydrogen-low")[0])
            ok, why = crew.available("agy:gone-model"); self.assertFalse(ok); self.assertIn("no model", why)

    def test_agy_model_list_is_read_once_and_kept_when_agy_fails(self):
        old = crew.AGY_MODELS; crew.AGY_MODELS = self.tmp / "agy-models.json"; self.addCleanup(setattr, crew, "AGY_MODELS", old)
        done = lambda rc, out: subprocess.CompletedProcess([], rc, out, "")
        with mock.patch.dict(os.environ), mock.patch.object(crew.subprocess, "run") as run:
            os.environ.pop("RAIDPOINT_TESTING", None)
            run.return_value = done(0, "Fetching available models...\ngemini-4-hydrogen-low\tGemini 4 Hydrogen (Low)\n")
            self.assertEqual(crew.agy_models(), {"gemini-4-hydrogen-low"}); crew.agy_models()
            self.assertEqual(run.call_count, 1)
            d = json.loads(crew.AGY_MODELS.read_text()); d["ts"] = 0; crew.AGY_MODELS.write_text(json.dumps(d))
            run.return_value = done(1, "")
            self.assertEqual(crew.agy_models(), {"gemini-4-hydrogen-low"})

    def test_agy_workers_are_capped(self):
        self.conf["crew"] = {"worker": ["agy:gemini-4-hydrogen-low"], "max_workers": 10, "max_workers_total": 16, "min_free_mb": 1}
        crew._save({"demo": {f"w-{i}": {"role": "worker", "link": "agy:gemini-4-hydrogen-low"} for i in range(2)}})
        busy = [{"name": f"w-{i}", "role": "worker", "link": "agy:gemini-4-hydrogen-low", "state": "working"} for i in range(2)]
        with mock.patch.object(crew, "members", return_value=busy), mock.patch.object(crew, "available", return_value=(True, "")), \
                mock.patch.object(crew, "_spawn") as spawn:
            with self.assertRaisesRegex(RuntimeError, "max_agy_workers"): crew.spawn_worker("demo", "x")
            spawn.assert_not_called()

    def test_claude_gets_a_small_context_window_and_agy_quota_is_seen(self):
        with mock.patch.dict(os.environ), mock.patch.object(core, "spawn_pane", return_value=("%1", self.dir, None)) as sp, \
                mock.patch.object(core, "register_agent"):
            os.environ.pop("RAIDPOINT_TESTING", None)
            crew._spawn("demo", crew.LEADER, "claude:opus", "hi", worktree=False)
        self.assertEqual(sp.call_args.kwargs["env"]["CLAUDE_CODE_AUTO_COMPACT_WINDOW"], "200000")
        self.assertTrue(crew.SCREEN_LIMIT_RE.search("Individual quota reached. Please upgrade your subscription"))

    def test_claude_counts_as_out_at_97_percent(self):
        core.PLAN_FILE.write_text(json.dumps({"ts": time.time(), "five_hour": {"used_percentage": 98, "resets_at": time.time() + 3600}}))
        ok, why = crew._claude_state(); self.assertFalse(ok); self.assertIn("5h", why)
        core.PLAN_FILE.write_text(json.dumps({"ts": time.time(), "five_hour": {"used_percentage": 40, "resets_at": time.time() + 3600}}))
        self.assertTrue(crew._claude_state()[0])

    def test_aliases_and_mentions(self):
        crew.set_alias("scm", "demo")
        self.assertEqual(crew.project_of("@scm"), "demo"); self.assertEqual(crew.project_of("demo"), "demo")
        self.assertEqual(crew.alias_of("demo"), "scm")
        self.assertEqual(crew.mentions("hey @scm and @nobody, also @SCM again; mail a@scm.com"), ["demo"])
        core.update_projects(lambda db: db.__setitem__("other", {"dir": self.dir}))
        with self.assertRaises(ValueError): crew.set_alias("scm", "other")         # taken
        with self.assertRaises(ValueError): crew.set_alias("bad alias", "other")
        with self.assertRaises(ValueError): crew.set_alias("luna", "other")       # the master's name
        self.assertIsNone(crew.project_of("@suna")); self.assertEqual(crew.mentions("hey @suna"), [])

    def test_leaders_sleep_and_wake_on_mention(self):
        crew.set_alias("scm", "demo"); crew.enable("demo")
        self.assertEqual(crew.supervise("demo"), [])                              # no heartbeat: nothing starts alone
        self.assertIsNone(crew._leader_pane("demo"))
        r = crew.wake("demo", "human", "please fix the login")                   # asleep: started with the message
        self.assertIn("leader on cmd:cat", r["delivery"]); time.sleep(1)
        pn = crew._leader_pane("demo"); self.assertIsNotNone(pn)
        self.assertIn("please fix the login", core.pane_text("demo", pn["id"]))
        self.assertEqual([i["status"] for i in crew.inbox("demo")], ["delivered"])
        self.assertTrue(any(m["to"] == "@scm" for m in core.team_read("demo")))   # the channel shows the mention
        r = crew.wake("demo", "Luna", "and add a test"); time.sleep(0.6)           # awake and idle: typed in
        self.assertEqual(r["delivery"], "delivered 1")
        self.assertIn("and add a test", core.pane_text("demo", pn["id"]))
        self.assertEqual(crew.sleep_if_idle("demo", idle_s=0), "leader asleep")    # idle: sleeps
        self.assertIsNone(crew._leader_pane("demo"))
        r = crew.wake("demo", "human", "back to work")                           # same model: resumed
        self.assertIn("resumed", r["delivery"])

    def test_a_busy_leader_keeps_the_message_queued(self):
        self.conf["crew"]["leader"] = ["cmd:sh -c 'while true; do date +%N; sleep 0.2; done'"]
        crew.enable("demo"); crew.ensure_leader("demo"); time.sleep(0.5)
        r = crew.wake("demo", "human", "when you can")
        self.assertEqual(r["delivery"], "leader busy: queued")
        self.assertEqual([i["status"] for i in crew.inbox("demo")], ["queued"])
        self.assertEqual(crew.sleep_if_idle("demo", idle_s=0), "")                 # never sleeps with mail waiting

    def test_quota_on_screen_locks_and_hands_over(self):
        crew.enable("demo"); crew.ensure_leader("demo"); time.sleep(0.5)
        pn = crew._leader_pane("demo")
        core.type_into("demo", pn["id"], "retry on HTTP 429 or a rate limit from the API"); time.sleep(0.5)   # just text: no lock
        self.assertEqual(crew._limit_on_screen("demo", pn["id"]), "")
        core.type_into("demo", pn["id"], "Error: usage limit reached, try later"); time.sleep(0.5)
        did = crew.supervise("demo")
        self.assertTrue(any("cmd locked" in d for d in did)); self.assertIn("cmd", crew.locks())
        self.assertTrue(any("no model available" in d for d in did))             # every link is cmd: none left

    def test_workers_and_mentions_wake_leaders_through_team_post(self):
        from raidpoint import tools
        crew.set_alias("scm", "demo"); crew.enable("demo")
        r = tools.TOOLS["team_post"][2]({"project": "demo", "to": "Lead", "text": "w-docs done: branch agent/docs-1"})
        self.assertIn("scm", r["woke"]); time.sleep(1)
        self.assertIsNotNone(crew._leader_pane("demo"))
        r = tools.TOOLS["team_post"][2]({"project": "demo", "to": "human", "text": "ping @scm about the deploy"})
        self.assertIn("scm", r["woke"])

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
        r = crew.results("demo")[-1]                                             # died without reporting: failed, typed
        self.assertEqual((r["status"], r["exit_reason"]), ("failed", "exited")); self.assertTrue(r["branch"].startswith("agent/"))
        r = crew.think("hello there")                                            # cmd:false fails, cmd:echo answers
        self.assertEqual(r["model"], "cmd:echo"); self.assertIn("hello there", r["answer"])
        with self.assertRaises(ValueError): crew.spawn_worker("demo", "  ")

    def test_a_worker_report_is_its_result_and_it_dies(self):
        from raidpoint import tools
        crew.set_alias("scm", "demo"); crew.enable("demo")
        w = crew.spawn_worker("demo", "fix typo", "typo", by="Lead"); time.sleep(0.5)
        os.environ["TMUX_PANE"] = w["pane"]                                       # tools called from inside the worker
        try:
            with self.assertRaises(ValueError): tools.TOOLS["spawn_worker"][2]({"project": "demo", "task": "x"})   # no recursion
            r = tools.TOOLS["team_post"][2]({"project": "demo", "to": "Lead", "text": "DONE: fixed the typo, branch pushed"})
        finally:
            del os.environ["TMUX_PANE"]
        self.assertEqual(r["result"], "completed")
        res = crew.results("demo")[-1]
        self.assertEqual(res["status"], "completed"); self.assertTrue(res["delivered"])  # written, then delivered
        self.assertIn("fixed the typo", res["summary"])
        time.sleep(0.5)
        self.assertNotIn(w["name"], {x["title"] for x in core.list_panes("demo")})       # the worker is gone
        self.assertTrue(any("[worker" in i["text"] and "completed" in i["text"] for i in crew.inbox("demo")))  # leader told
        self.assertIsNotNone(crew._leader_pane("demo"))                                  # ...and woken

    def test_watchdog_stalls_a_frozen_worker(self):
        crew.enable("demo")
        self.conf["crew"]["worker"] = ["cmd:sleep 300"]                           # a worker that never moves
        w = crew.spawn_worker("demo", "hang", "hang", by="human"); time.sleep(0.5)
        old = (crew.STALL_S, crew.STALL_GRACE_S); crew.STALL_S, crew.STALL_GRACE_S = 1, 1
        self.addCleanup(lambda: (setattr(crew, "STALL_S", old[0]), setattr(crew, "STALL_GRACE_S", old[1])))
        crew.supervise("demo"); time.sleep(1.2)                                   # first look: records the screen
        did = crew.supervise("demo"); self.assertTrue(any("interrupted" in d for d in did))
        time.sleep(1.2); did = crew.supervise("demo")
        self.assertTrue(any("stalled" in d for d in did))
        self.assertEqual(crew.results("demo")[-1]["status"], "stalled")
        self.assertTrue(any("worker w-hang stalled" in m["text"] for m in core.team_read("demo")))   # by human: posted to you

    def test_steer_and_stop(self):
        w = crew.spawn_worker("demo", "long job", "long", by="Lead"); time.sleep(0.5)
        crew.steer("demo", w["name"], "use the new API"); time.sleep(0.4)
        self.assertIn("use the new API", core.pane_text("demo", w["pane"]))
        r = crew.stop("demo", w["name"]); self.assertEqual(r["status"], "interrupted")
        with self.assertRaises(ValueError): crew.steer("demo", w["name"], "x")

    def test_channel_commands(self):
        crew.set_alias("scm", "demo")
        self.assertIn("to @scm", crew.chat("demo", "please review the PR"))                  # plain text -> its leader
        self.assertIsNotNone(crew._leader_pane("demo"))
        self.assertIn("woke @scm", crew.chat(crew.GENERAL, "@scm status please"))           # @ from #general
        self.assertEqual(core.team_read(crew.GENERAL)[-1]["text"], "@scm status please")    # and it stays in #main
        self.assertIn("queued", crew.chat("demo", "/task write the changelog"))
        self.assertEqual(core.task_list("demo")[-1]["title"], "write the changelog")
        r = crew.chat("demo", "/worker add a test"); self.assertIn("started w-", r)
        name = r.split()[1]
        self.assertIn("stopped", crew.chat("demo", f"/stop {name}"))
        self.assertIn("Luna is not connected", crew.chat(crew.GENERAL, "good morning"))   # no master yet: stays on #general
        self.assertEqual(core.team_read(crew.GENERAL)[-1]["text"], "good morning")
        self.assertIn("commands", crew.chat("demo", "/help"))
        with self.assertRaises(ValueError): crew.chat("demo", "/nope")
        with self.assertRaises(ValueError): crew.chat(crew.GENERAL, "/task x")              # needs a project channel

    def test_privileged_pc_worker_needs_a_human_allow_and_dies_with_its_job(self):
        from raidpoint import mobile, tools
        crew.set_alias("scm", "demo"); crew.enable("demo")
        games = self.tmp / "games"; games.mkdir()
        self.conf["node"] = {"folders": [str(games)]}
        r = crew.request_privilege("demo", "rename the mod files", "needs my PC folder", folder=str(games))
        self.assertEqual(r["status"], "pending")
        self.assertIn("/allow @scm", core.team_read("demo")[-1]["text"])                    # Kleber is asked
        crew.ensure_leader("demo"); time.sleep(0.5)                                          # an agent tries to allow itself
        os.environ["TMUX_PANE"] = crew._leader_pane("demo")["id"]
        try:
            with self.assertRaises(PermissionError): crew.chat("demo", "/allow @scm")
        finally:
            del os.environ["TMUX_PANE"]
        raid = mobile.Raid(core)
        rpc = lambda path, body: mobile.handle(raid, {"path": path, "body": body})[1]
        self.assertEqual(crew.node_tick("hub", rpc), [])                                      # not allowed yet: nothing runs
        self.assertIn("allowed", crew.chat("demo", "/allow @scm"))                            # Kleber (not in an agent pane)
        did = crew.node_tick("hub", rpc)
        self.assertTrue(any("started in " + str(games) in d for d in did), did)               # inside the allowed folder
        rid = crew.privileges("running")[0]["id"]
        self.assertEqual(crew.node_report(rid, "DONE: renamed 12 files"), "completed")        # the worker reports
        did = crew.node_tick("hub", rpc); self.assertTrue(any("completed (reported)" in d for d in did))
        self.assertEqual(crew.privileges()[0]["status"], "done")                              # the grant is over
        self.assertNotEqual(core.tmux_local("has-session", "-t", f"=priv-{rid}").returncode, 0)  # the worker is gone
        res = crew.results("demo")[-1]
        self.assertEqual((res["status"], res["privileged"]), ("completed", True))
        self.assertTrue(any("renamed 12 files" in i["text"] for i in crew.inbox("demo")))      # the leader is told
        with self.assertRaises(ValueError): crew.chat("demo", "/allow @scm")                  # nothing pending any more

    def test_node_folder_jail_and_deny(self):
        safe = self.tmp / "safe"; safe.mkdir()
        with self.assertRaises(ValueError): crew._node_folder({"folder": "/etc", "alias": "x"}, ["/nonexistent"])   # nowhere allowed
        with self.assertRaises(ValueError): crew._node_folder({"folder": "", "alias": "x"}, [])                     # none set: refuse
        self.conf["node"] = {"folders": ["~", "/"]}; self.assertEqual(crew.node_cfg()["folders"], [])            # never home or /
        self.conf["node"] = {"folders": ["~", "/"], "allow_home": True}                                           # opted in:
        self.assertEqual(crew.node_cfg()["folders"], [os.path.realpath(os.path.expanduser("~"))])                 # home, never /
        self.assertEqual(crew._node_folder({"folder": "/etc", "alias": "x"}, [str(safe)]), str(safe))  # falls back inside
        self.assertFalse(crew._inside("/", ["/"]))
        crew.set_alias("scm", "demo")
        crew.request_privilege("demo", "do x", "y")
        self.assertIn("denied", crew.chat("demo", "/deny @scm"))
        self.assertEqual(crew.privileges()[0]["status"], "denied")

    def test_suna_master_bridge(self):
        from raidpoint import orchestrator
        crew.set_alias("scm", "demo")
        self.conf["crew"]["master"] = "orchestrator"
        sent = []
        class FakeSuna:
            def send(self, text, on_delta=None):
                sent.append(text); return "Ok!\n@scm please run the tests and report back."
        old = orchestrator.get_provider; orchestrator.get_provider = lambda *a, **k: FakeSuna()
        self.addCleanup(setattr, orchestrator, "get_provider", old)
        r = crew.chat(crew.GENERAL, "how is scm doing?")
        self.assertEqual(r, "Luna answered and woke @scm")
        self.assertIn("@scm (demo): leader asleep", sent[0])                       # she gets the crew briefing
        self.assertIn("PC nodes: none has ever connected", sent[0])                # ...and whether the PC is there
        crew.node_seen("neko-pc"); self.assertIn("neko-pc online", crew.master_briefing())
        self.assertEqual(core.team_read(crew.GENERAL)[-1]["from"], "luna")          # her answer on #general
        self.assertTrue(any(i["from"] == "luna" for i in crew.inbox("demo")))      # her @scm line woke the leader
        self.conf["crew"]["briefing"] = False                                      # she has her own tools now:
        FakeSuna.send = lambda self_, text, on_delta=None: "Awake: @scm is working."  # a mention is not an order
        n = len(crew.inbox("demo"))
        self.assertEqual(crew.chat(crew.GENERAL, "who is awake?"), "Luna answered")
        self.assertEqual(len(crew.inbox("demo")), n)

    def test_leader_replies_reach_the_channel(self):
        import io, contextlib, importlib.util
        from importlib.machinery import SourceFileLoader
        crew.set_alias("scm", "demo"); crew.enable("demo")
        crew.wake("demo", "luna", "@scm what is the status?"); time.sleep(1)
        lead = crew._leader_pane("demo")
        tr = self.tmp / "t.jsonl"
        tr.write_text("\n".join(json.dumps(e) for e in [
            {"type": "user", "message": {"content": "Messages for you: what is the status?"}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "Checking the board."}, {"type": "tool_use", "name": "x"}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "content": "ok"}]}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "Status: 2 tasks open, CI green."}]}}]))
        self.assertEqual(crew.last_assistant_text(str(tr)), "Checking the board.\n\nStatus: 2 tasks open, CI green.")
        cli = SourceFileLoader("raidpoint_cli_hook", str(ROOT / "bin" / "raidpoint")).load_module()
        os.environ["TMUX_PANE"] = lead["id"]
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                sys.stdin = io.StringIO(json.dumps({"hook_event_name": "Stop", "cwd": self.dir, "session_id": "s1", "transcript_path": str(tr)}))
                cli.cmd_hook()
        finally:
            del os.environ["TMUX_PANE"]; sys.stdin = sys.__stdin__
        reply = [m for m in core.team_read("demo") if m.get("kind") == "reply"]
        self.assertEqual(reply[-1]["from"], crew.LEADER); self.assertIn("CI green", reply[-1]["text"])
        self.assertTrue(any("CI green" in m["text"] for m in core.team_read(crew.GENERAL)))      # Luna asked: #main too
        self.assertEqual(crew.relay_reply("demo", "again"), "")                                 # once per turn

    def test_no_duplicate_when_the_leader_already_posted_and_screen_fallback(self):
        crew.set_alias("scm", "demo"); crew.enable("demo")
        crew.ensure_leader("demo"); time.sleep(0.5)
        crew.wake("demo", "human", "hello"); time.sleep(0.3)
        core.team_post("demo", crew.LEADER, "human", "hi, I am on it")                          # it spoke on the channel itself
        self.assertEqual(crew.relay_reply("demo", "hi, I am on it (terminal)"), "")
        noisy = "● Here is the plan:\n  1. fix\n────────\n❯ \n  ⏵⏵ bypass permissions on (shift+tab to cycle)\n✻ Baked for 6s · done\n  ⎿  Read 2 files"
        self.assertEqual(crew.clean_screen(noisy), "Here is the plan:\n  1. fix")
        core.update_projects(lambda db: db.__setitem__("demo2", {"dir": self.dir})); crew.enable("demo2")
        crew.ensure_leader("demo2"); time.sleep(0.5); pn = crew._leader_pane("demo2")
        core.type_into("demo2", pn["id"], "the answer is 42"); time.sleep(0.3)               # what the agent "said"
        st = crew._state("demo2"); st["turn"] = {"since": time.time() - 30, "before": "", "relayed": False}; crew._save_state("demo2", st)
        crew._idle_for("demo2", pn["id"])
        st = crew._state("demo2"); st["since"] = time.time() - 20; crew._save_state("demo2", st)  # quiet for a while
        self.assertEqual(crew.relay_from_screen("demo2"), "relayed (screen)")
        self.assertIn("the answer is 42", core.team_read("demo2")[-1]["text"])

    def test_hub_api_for_suna(self):
        import threading, urllib.request, urllib.error
        from raidpoint import hub
        crew.set_alias("scm", "demo")
        old_get = core.secret_get; self.addCleanup(setattr, core, "secret_get", old_get)
        core.secret_get = lambda p, n: "hub-secret" if (p, n) == hub.TOKEN else None
        srv = hub.make_server("127.0.0.1", 0); threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        url = f"http://127.0.0.1:{srv.server_port}/mcp"
        def rpc(method, params=None, tok="hub-secret"):
            req = urllib.request.Request(url, data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}).encode(),
                                         headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=20) as r: return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e: return e.code, {}
        self.assertEqual(rpc("tools/list", tok="wrong")[0], 401)
        code, j = rpc("tools/list"); names = {t["name"] for t in j["result"]["tools"]}
        self.assertEqual(names, hub.HUB_TOOLS & names); self.assertIn("crew_status", names)
        self.assertFalse({"spawn_agent", "run_with_secrets", "send_message", "request_privilege", "spawn_worker"} & names)
        code, j = rpc("tools/call", {"name": "spawn_agent", "arguments": {"project": "demo", "agent": "x"}})
        self.assertTrue(j["result"]["isError"])                                     # not hers
        code, j = rpc("tools/call", {"name": "team_post", "arguments": {"project": "demo", "to": "@scm", "text": "run the tests"}})
        self.assertFalse(j["result"]["isError"], j); time.sleep(1)
        self.assertEqual(crew.inbox("demo")[-1]["from"], "luna")                    # she woke the leader, as suna
        with self.assertRaises(ValueError): hub.make_server("0.0.0.0", 0)          # never on every interface
        token = core.CALLER.set("luna")
        try: self.assertFalse(crew.is_human())                                      # the hub can never /allow
        finally: core.CALLER.reset(token)

    def test_suna_reviews_tasks_marked_done(self):
        from raidpoint import orchestrator
        crew.set_alias("scm", "demo"); self.conf["crew"]["master"] = "orchestrator"
        sent = []
        class FakeSuna:
            def send(self, text, on_delta=None):
                sent.append(text); return "Not finished.\n@scm the mobile layout still overflows, fix it."
        old = orchestrator.get_provider; orchestrator.get_provider = lambda *a, **k: FakeSuna()
        self.addCleanup(setattr, orchestrator, "get_provider", old)
        t = core.task_add("demo", "fix the mobile login", "human")
        core.task_finish("demo", t["id"], "Lead", "done", "fixed, branch agent/login-1")           # queued, not blocking
        self.assertEqual(sent, [])
        did = crew.process_reviews()
        self.assertTrue(did and "woke @scm" in did[0], did)
        self.assertIn("REVIEW", sent[0]); self.assertIn("fix the mobile login", sent[0])
        self.assertTrue(any("overflows" in i["text"] for i in crew.inbox("demo")))                 # the leader hears what to fix
        self.assertEqual(crew.process_reviews(), [])                                               # once

    def test_leaders_and_suna_really_talk_and_the_heartbeat_round(self):
        from raidpoint import orchestrator, tools
        crew.set_alias("scm", "demo"); self.conf["crew"]["master"] = "orchestrator"; self.conf["crew"]["briefing"] = False
        core.update_projects(lambda db: db.__setitem__("other", {"dir": self.dir})); crew.set_alias("oth", "other")
        sent, answers = [], ["ok"]
        class FakeSuna:
            def send(self, text, on_delta=None): sent.append(text); return answers.pop(0) if answers else "ok"
        old = orchestrator.get_provider; orchestrator.get_provider = lambda *a, **k: FakeSuna()
        self.addCleanup(setattr, orchestrator, "get_provider", old)
        old_who = core.whoami; core.whoami = lambda p: crew.LEADER; self.addCleanup(setattr, core, "whoami", old_who)
        # a leader writes to Luna -> #main + her inbox -> her chat; a quiet "ok" wakes no one
        r = tools.t_team_post({"project": "demo", "to": "luna", "text": "the deploy needs a DB migration, can I run it?"})
        self.assertEqual(r["luna"], "queued for Luna")
        self.assertTrue(any(m["from"] == "@scm" and m["to"] == "luna" for m in core.team_read(crew.GENERAL)))
        self.assertEqual(crew.process_master(), ["@scm -> luna: ok"]); self.assertIn("DB migration", sent[-1])
        self.assertEqual(crew.inbox("demo"), [])
        answers.append("ok\n\nNo, the web app does not update by itself.\n\nQuick tip: say X")    # crossed with Kleber's talk
        tools.t_team_post({"project": "demo", "to": "luna", "text": "RESULT done"})                # asks nothing: Luna not called
        self.assertEqual(crew.process_master(), []); self.assertEqual(crew.inbox("demo"), [])
        tools.t_team_post({"project": "demo", "to": "luna", "text": "RESULT partial\nNEED: is it ok?"})
        self.assertEqual(crew.process_master(), ["@scm -> luna: ok"]); self.assertEqual(crew.inbox("demo"), [])
        self.assertEqual(crew._for_agents("Merge it.\n\nQuick tip: say \"merge\"."), "Merge it.")
        # a real answer goes back to the leader
        answers.append("Yes, run it on staging first.")
        tools.t_team_post({"project": "demo", "to": "@suna", "text": "migration ready, can I run it?"})
        crew.process_master()
        self.assertTrue(any("staging" in i["text"] and i["from"] == "luna" for i in crew.inbox("demo")))
        # the leader's answer to Luna is read by Luna (not only posted on #main)
        st = crew._state("demo"); st["turn"] = {"since": time.time(), "relayed": False, "from_suna": True, "askers": ["luna"]}
        crew._save_state("demo", st); crew.relay_reply("demo", "migration done on staging")
        crew.process_master(); self.assertIn("migration done on staging", sent[-1])
        # a leader asked by another leader answers it back; the hop guard stops ping-pong
        st = crew._state("demo"); st["turn"] = {"since": time.time(), "relayed": False, "askers": ["@oth"]}
        crew._save_state("demo", st); crew.relay_reply("demo", "the API field is called total_cents")
        self.assertTrue(any("total_cents" in i["text"] for i in crew.inbox("other")))
        self.assertTrue(all(crew.hop_ok("@a", "@b", per_hour=3) for _ in range(3))); self.assertFalse(crew.hop_ok("@a", "@b", per_hour=3))
        # heartbeat round: only with autonomy on, outside quiet hours, once per period
        noon = time.mktime(time.strptime("2026-12-09 12:00", "%Y-%m-%d %H:%M"))
        self.assertEqual(crew.patrol(noon), "")
        self.conf["crew"]["autonomy"] = True
        self.assertTrue(crew.patrol(noon)); self.assertIn("HEARTBEAT ROUND", sent[-1])
        self.assertEqual(crew.patrol(noon + 600), "")                                   # not again within 3h
        core.PLAN_FILE.write_text(json.dumps({"ts": time.time(), "five_hour": {"used_percentage": 91, "resets_at": time.time() + 3600}}))
        self.assertIn("five_hour", crew.usage_too_high())
        self.assertEqual(crew.patrol(noon + 5 * 3600), "")                             # Kleber's usage first
        core.PLAN_FILE.unlink()
        self.assertEqual(crew.patrol(noon + 4 * 3600 + 11 * 3600), "")                 # 03:00: quiet hours

    def test_worker_caps_time_budget_and_fresh_leader_context(self):
        crew.set_alias("scm", "demo"); crew.enable("demo")
        self.conf["crew"].update(max_workers=1, max_workers_total=5, worker_max_min=1)
        w = crew.spawn_worker("demo", "first task")
        with self.assertRaises(RuntimeError) as e: crew.spawn_worker("demo", "second task")       # one per project here
        self.assertIn("UNABLE", str(e.exception))
        self.conf["crew"]["min_free_mb"] = 10 ** 9
        self.conf["crew"]["max_workers"] = 5
        with self.assertRaises(RuntimeError) as e: crew.spawn_worker("demo", "needs RAM")           # not enough free RAM
        self.assertIn("free RAM", str(e.exception)); self.conf["crew"]["min_free_mb"] = 1
        # time budget: a wrap-up note first, then it is finished
        rost = crew.roster(); rost["demo"][w["name"]]["since"] = time.time() - 70; crew._save(rost)
        m = next(x for x in crew.members("demo") if x["name"] == w["name"])
        self.assertIn("wrap up", crew._watch_worker("demo", m)); time.sleep(0.5)
        self.assertIn("[from the crew]", core.pane_text("demo", w["pane"]).replace("\n", ""))
        rost = crew.roster(); rost["demo"][w["name"]]["since"] = time.time() - 60 - 700; crew._save(rost)
        self.assertIn("time budget", crew._watch_worker("demo", m))
        self.assertEqual(crew.results("demo")[-1]["exit_reason"], "timeout")
        # leaders: resumed while young, a fresh context from HANDOVER.md when old
        crew.ensure_leader("demo"); time.sleep(0.3)
        info = crew.roster()["demo"][crew.LEADER]; self.assertIn("context_since", info)
        crew.handover_file("demo").parent.mkdir(parents=True, exist_ok=True)
        crew.handover_file("demo").write_text("Goal: ship the store. Next: payment links.")
        core.run_tmux("demo", "kill-pane", "-t", crew._leader_pane("demo")["id"])
        rost = crew.roster(); rost["demo"][crew.LEADER]["context_since"] = time.time() - 30 * 3600; crew._save(rost)
        crew.ensure_leader("demo"); time.sleep(0.5)
        self.assertIn("payment links", core.pane_text("demo", crew._leader_pane("demo")["id"], 80))
        self.assertGreater(crew.roster()["demo"][crew.LEADER]["context_since"], time.time() - 60)

    def test_auto_update_on_push_and_rollback(self):
        git = lambda d, *a: subprocess.run(["git", "-C", str(d), "-c", "user.email=t@t", "-c", "user.name=t", *a], capture_output=True, text=True, check=True)
        bare = self.tmp / "gh.git"; subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
        work = self.tmp / "ws"; other = self.tmp / "laptop"
        subprocess.run(["git", "clone", "-q", str(bare), str(work)], check=True); git(work, "commit", "-q", "--allow-empty", "-m", "one"); git(work, "push", "-q", "-u", "origin", "HEAD:main")
        subprocess.run(["git", "clone", "-q", str(bare), str(other)], check=True)
        core.update_projects(lambda db: db.__setitem__("app", {"dir": str(work)}))
        (other / "f.txt").write_text("x"); git(other, "add", "."); git(other, "commit", "-q", "-m", "feature x"); git(other, "push", "-q")
        did = crew.sync_workspaces(force=True)
        self.assertIn("app: pulled 1", did); self.assertTrue((work / "f.txt").exists())
        self.assertIn("pulled 1 commit(s) from GitHub: feature x", core.team_read("app")[-1]["text"])
        (work / "f.txt").write_text("leader is editing")                                   # a leader's half-done work
        (other / "f.txt").write_text("y"); git(other, "commit", "-qam", "feature y"); git(other, "push", "-q")
        self.assertIn("app: not pulled (dirty)", crew.sync_workspaces(force=True))
        self.assertEqual((work / "f.txt").read_text(), "leader is editing")                # untouched
        self.assertEqual(crew.sync_workspaces(force=True), [])                             # told once
        # self-update: a broken new version is rolled back by itself
        lib = self.tmp / "prefix" / "lib" / "devraid"; (lib / "raidpoint").mkdir(parents=True)
        for f in ("core", "crew", "web", "hub", "tools"): (lib / "raidpoint" / f"{f}.py").write_text("")
        (lib / "raidpoint" / "__init__.py").write_text(""); (lib / "COMMIT").write_text("aaaaaaa")
        src = self.tmp / "src"; src.mkdir()
        (src / "Makefile").write_text("install-headless:\n\tprintf 'def broken(:\\n' > $(PREFIX)/lib/devraid/raidpoint/web.py\n\techo bbbbbbb > $(PREFIX)/lib/devraid/COMMIT\n")
        old_root, old_mode = core.APP_ROOT, core.install_mode
        core.APP_ROOT = lib; core.install_mode = lambda: "release"
        self.addCleanup(lambda: (setattr(core, "APP_ROOT", old_root), setattr(core, "install_mode", old_mode)))
        msg = crew.self_update(str(src), "app", restart=False)
        self.assertIn("FAILED, rolled back to aaaaaaa", msg)
        self.assertEqual((lib / "raidpoint" / "web.py").read_text(), "")                   # the old copy is back
        (src / "Makefile").write_text("install-headless:\n\techo bbbbbbb > $(PREFIX)/lib/devraid/COMMIT\n")
        self.assertIn("updated aaaaaaa → bbbbbbb", crew.self_update(str(src), "app", restart=False))
        self.assertEqual(len(list(crew._versions_dir().iterdir())), 2)                     # older installs kept
        self.assertIn("rolled back to", crew.self_rollback(restart=False))
        self.assertEqual((lib / "COMMIT").read_text().strip(), "aaaaaaa")

    def test_leader_posting_in_another_channel_is_its_alias_and_never_wakes_itself(self):
        from raidpoint import tools
        crew.set_alias("raid", "demo")
        core.update_projects(lambda db: db.__setitem__("other", {"dir": self.dir})); crew.set_alias("oth", "other")
        old_who = core.whoami; core.whoami = lambda p=None: crew.LEADER if p == "demo" else "agent %39"
        self.addCleanup(setattr, core, "whoami", old_who)
        tok = tools.DEFAULT_PROJECT.set("demo"); self.addCleanup(tools.DEFAULT_PROJECT.reset, tok)
        woken = []
        with mock.patch.object(crew, "wake", lambda x, frm, text, **k: woken.append((x, frm)) or {}):
            r = tools.t_team_post({"project": "other", "to": "@oth", "text": "STATUS idle\nDID: told by @raid"})
        self.assertEqual(woken, [("other", "@raid")])                 # sender is @raid, and @raid in the text wakes no one
        self.assertEqual(list(r["woke"]), ["oth"])

    def test_reports_that_ask_nothing_do_not_call_luna(self):
        n = crew.needs_master
        self.assertFalse(n("ACK")); self.assertFalse(n("WILCO store audit"))
        self.assertFalse(n("STATUS working\nDID: started a worker\nNEXT: PR\nNEED: -"))
        self.assertFalse(n("RESULT done\nDID: PR #35 merged\nNEED: -\nREF: x"))
        self.assertTrue(n("RESULT partial\nDID: half\nNEED: OK to merge #37 into main?"))
        self.assertTrue(n("RESULT blocked\nDID: CI red"))
        self.assertTrue(n("Can I run the migration on staging?"))
        self.assertFalse(n("the deploy is live"))

    def test_main_is_the_team_room(self):
        crew.set_alias("scm", "demo"); crew.enable("demo")
        core.update_projects(lambda db: db.__setitem__("other", {"dir": self.dir})); crew.set_alias("oth", "other"); crew.enable("other")
        core.team_post("demo", crew.LEADER, "human", "[scm] DONE: the store fix is live")            # a leader report
        core.team_post("demo", "w-x", crew.LEADER, "[worker w-x completed] raw output")             # worker detail
        core.team_post("demo", "crew", "all", "@scm is up", kind="crew")                            # system line
        main = core.team_read(crew.GENERAL, limit=50)
        self.assertTrue(any(m["from"] == "@scm" and m.get("via") == "demo" and "store fix" in m["text"] for m in main))
        self.assertFalse(any("raw output" in m["text"] or m["text"] == "@scm is up" for m in main))
        card = next(c for c in crew.feed(crew.GENERAL) if "store fix" in c["text"])              # what the clients draw
        self.assertEqual((card["via"], card["via_alias"], card["from"]), ("demo", "scm", "@scm"))
        # @all wakes every leader; a plain line goes only to Luna (no leader woken)
        r = crew.chat(crew.GENERAL, "@all quick status please")
        self.assertIn("@scm", r); self.assertIn("@oth", r)
        self.assertTrue(crew.inbox("demo") and crew.inbox("other"))
        n = len(crew.inbox("demo")); crew.chat(crew.GENERAL, "good night everyone"); self.assertEqual(len(crew.inbox("demo")), n)
        from raidpoint import orchestrator
        asked = []
        class FakeLuna:
            def send(self, text, on_delta=None, session=None): asked.append(text); return "ok, I will explain"
        old = orchestrator.get_provider; orchestrator.get_provider = lambda *a, **k: FakeLuna()
        self.addCleanup(setattr, orchestrator, "get_provider", old); self.conf["crew"]["master"] = "orchestrator"
        r = crew.chat(crew.GENERAL, "@oth yes, @luna explain the rules to it")             # a leader AND Luna
        self.assertIn("asked Luna", r); self.assertTrue(asked and "explain the rules" in asked[-1])

    def test_overview_for_luna_in_one_call(self):
        crew.set_alias("scm", "demo"); crew.enable("demo")
        core.task_add("demo", "fix the login", "human")
        crew.node_seen("satelite", ["home", "pc"])
        nodes = json.loads(crew.NODES.read_text()); nodes["satelite"]["ts"] -= 3600; core.write_json_atomic(crew.NODES, nodes)  # the PC is off
        crew.node_seen("srv", ["root"])
        o = crew.overview_for_master()
        self.assertIn("VPS", o["crew_runs_on"])
        self.assertEqual(o["projects"][0]["alias"], "@scm"); self.assertEqual(o["projects"][0]["open_tasks"], 1)
        self.assertFalse(o["machines"]["satelite"]["online"]); self.assertTrue(o["machines"]["srv"]["online"])
        self.assertEqual({x["name"] for x in o["super_agents"]}, {"@root", "@home"})
        self.assertIn("leader", o["models_now"])
        from raidpoint import hub
        self.assertIn("crew_overview", hub.HUB_TOOLS)

    def test_resume_only_when_a_conversation_exists_in_the_folder(self):
        home = self.tmp / "home"; old = Path.home
        Path.home = classmethod(lambda cls: home); self.addCleanup(setattr, Path, "home", old)
        self.assertFalse(crew._has_conversation("demo", "claude:opus"))
        import re as _re
        key = _re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(self.dir))
        d = home / ".claude" / "projects" / key; d.mkdir(parents=True); (d / "s.jsonl").write_text("{}")
        self.assertTrue(crew._has_conversation("demo", "claude:opus"))
        self.assertTrue(crew._has_conversation("demo", "agy:x"))

    def test_remote_project_attaches_to_the_crew_session_on_the_server(self):
        core.update_projects(lambda db: db.__setitem__("scm (VPS)", {"host": "vps", "dir": "/srv/scm", "socket": "tp",
                                                                      "session": "neodelta-next", "transport": "ssh"}))
        self.assertEqual(core.sess("scm (VPS)"), "neodelta-next"); self.assertEqual(core.sess("demo"), "demo")
        argv = core.remote_argv("scm (VPS)", core.load_projects()["scm (VPS)"])
        self.assertEqual(argv[:3], ["ssh", "-t", "vps"])
        self.assertIn("'tmux' '-L' 'tp' 'new-session' '-A' '-s' 'neodelta-next'", argv[3])

    def test_crew_session_has_only_the_leader(self):
        core.update_projects(lambda db: db["demo"].__setitem__("startup", ["sleep 300"]))     # what a person opens by hand
        crew.enable("demo"); crew.ensure_leader("demo"); time.sleep(0.5)
        self.assertEqual([x["title"] for x in core.list_panes("demo")], [crew.LEADER])           # no idle extra agent

    def test_feed_activity_and_overview(self):
        crew.set_alias("scm", "demo"); crew.enable("demo")
        core.team_post("demo", core.HUMAN, "@scm", "please fix the login", kind="mention")
        core.team_post("demo", "crew", "all", "@scm is up on cmd:cat", kind="crew")
        core.team_post("demo", crew.LEADER, "all", "on it", kind="reply")
        core.team_post("demo", "w-x", crew.LEADER, "[worker w-x completed]\nbranch: agent/x-1", kind="result")
        core.team_post("demo", "loja", "all", "✗ FAILED  abc1234  deps", kind="deploy")
        t = core.task_add("demo", "write docs", "human"); core.task_finish("demo", t["id"], "Lead", "done")
        f = crew.feed("demo")
        self.assertEqual([c["type"] for c in f], ["msg", "system", "reply", "result", "deploy", "task"])
        self.assertEqual((f[0]["from"], f[2]["from"]), ("you", "@scm"))
        self.assertEqual((f[3]["status"], f[4]["status"], f[5]["status"]), ("completed", "failed", "done"))
        crew.ensure_leader("demo"); w = crew.spawn_worker("demo", "tests", "t", by="Lead"); time.sleep(0.5)
        a = crew.activity("demo")
        self.assertEqual(a["alias"], "scm"); self.assertIn(a["leader"]["state"], ("idle", "working"))
        self.assertEqual([x["name"] for x in a["workers"]], [w["name"]])
        ov = {r["project"]: r for r in crew.overview()}
        self.assertEqual(ov["demo"]["workers"], 1); self.assertGreater(ov["demo"]["last_ts"], 0)

    def test_super_progress_offset_cap_heartbeat(self):
        base = self.tmp / "claude"; os.environ["CLAUDE_CONFIG_DIR"] = str(base)
        self.addCleanup(os.environ.pop, "CLAUDE_CONFIG_DIR", None)
        folder = os.path.realpath(self.dir); d = base / "projects" / re.sub(r"[^A-Za-z0-9]", "-", folder); d.mkdir(parents=True)
        say = lambda *c: json.dumps({"type": "assistant", "message": {"content": list(c)}}) + "\n"
        log = d / "a.jsonl"
        log.write_text(say({"type": "text", "text": "Checking the disk."},
                           {"type": "tool_use", "id": "1", "name": "Bash", "input": {"command": "df -h"}})
                       + json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "1", "content": "OUTPUT"}]}}) + "\n")
        st = {"id": "x", "folder": folder, "link": "claude:opus", "session": "none", "started": 1000.0}
        sent = []; rpc = lambda path, body: sent.append(body["lines"])
        def down(path, body): raise RuntimeError("no network")
        with self.assertRaises(RuntimeError): crew.node_progress(st, "n", down, now=1010)
        self.assertNotIn("offsets", st)                                          # nothing moved: it is sent again
        crew.node_progress(st, "n", rpc, now=1020)
        self.assertEqual(sent, [["Checking the disk.", "▸ $ df -h"]])              # never the tool's output
        crew.node_progress(st, "n", rpc, now=1030); crew.node_progress(st, "n", rpc, now=1100)
        self.assertEqual(len(sent), 1)                                           # nothing new: nothing sent
        crew.node_progress(st, "n", rpc, now=1330)
        self.assertEqual(sent[-1], ["still working (no new output for 5 min)"])
        crew.node_progress(st, "n", rpc, now=1400); self.assertEqual(len(sent), 2)       # at most one every 5 min
        crew.node_progress(st, "n", rpc, now=1640); self.assertIn("10 min", sent[-1][0])
        with open(log, "a") as f: f.write(say({"type": "text", "text": "\n".join(f"line {i}" for i in range(40))}) + '{"partial')
        crew.node_progress(st, "n", rpc, now=1700)
        self.assertEqual((len(sent[-1]), sent[-1][0], sent[-1][-1]), (15, "… 26 more", "line 39"))
        big = crew.cap_progress(["y" * 900] * 10)
        self.assertLessEqual(len("\n".join(big)), crew.PROGRESS_CHARS); self.assertTrue(big[0].endswith("more"))

    def test_super_progress_endpoint(self):
        from raidpoint import mobile
        raid = mobile.Raid(core); call = lambda **body: mobile.handle(raid, {"path": "/raid/crew/progress", "body": body})
        names, get = core.secret_names, core.secret_get
        self.addCleanup(lambda: (setattr(core, "secret_names", names), setattr(core, "secret_get", get)))
        core.secret_names = lambda p: ["TOKEN"] if p == "demo" else []; core.secret_get = lambda p, n: "hunter2-very-secret"
        rid = crew.request_super("root", "look", by=core.HUMAN, allowed=True)["request"]
        self.assertEqual(call(id=rid, node="vps", lines=["a"])[0], 400)                      # not claimed yet
        crew.claim_privilege("vps", ("root",))
        self.assertEqual(call(id=rid, node="other", lines=["a"])[0], 400)                    # another node
        self.assertEqual(call(id=rid, node="vps", lines="a")[0], 400)
        code, _ = call(id=rid, node="vps", lines=["key hunter2-very-secret", "$ curl hunter2-ve…"])
        self.assertEqual(code, 200)
        m = core.team_read("_root")[-1]
        self.assertEqual((m["kind"], m["from"], m["to"]), ("progress", "@root", "all"))
        self.assertEqual(m["text"], "key «secret»\n$ curl «secret»…")
        self.assertEqual(crew.feed("_root")[-1]["type"], "progress")
        crew.report_privilege(rid, "done", node="vps")
        self.assertEqual(call(id=rid, node="vps", lines=["late"])[0], 400)                   # the session is over

    def test_super_agent_error_only_from_the_cli_banner(self):
        for l in ("Login expired · Please run /login", "  ⎿  Invalid API key · Please run /login", "● API Error: 401 {...} · Please run /login"):
            self.assertEqual(crew.agent_error(["▸ $ ls", l]), "login", l)
        for l in ("Claude AI usage limit reached|1733", "You've hit your limit · resets 3pm", "5-hour limit reached ∙ resets 2pm"):
            self.assertEqual(crew.agent_error([l]), "limit", l)
        for l in ("TASK: detect \"Login expired\" in the output", "▸ $ grep 'Please run /login' x", "The site returns 429, rate limit reached",
                  "limit reached in the nginx config, I will raise it"):
            self.assertEqual(crew.agent_error([l]), "", l)
        self.assertEqual(crew.agent_error(["Login expired · Please run /login"] + ["fine now"] * 6), "")   # old news

    def test_super_login_expired_blocks_tells_once_and_asks_to_retry(self):
        from raidpoint import mobile, notify
        raid = mobile.Raid(core); rpc = lambda path, body: mobile.handle(raid, {"path": path, "body": body})[1]
        crew.request_super("root", "free disk space", by=core.HUMAN, allowed=True)
        first = crew.claim_privilege("vps", ["root"])
        got = rpc("/raid/crew/progress", {"id": first["id"], "node": "vps", "lines": ["Login expired · Please run /login"]})
        self.assertEqual(got["blocked"], "its login expired")
        x = {i["target"]: i for i in crew.supers()}["root"]
        self.assertEqual((x["session"], x["error"], x["task"]), ("blocked", "its login expired", "free disk space"))
        told = [m for m in core.team_read("_root") if m["to"] == core.HUMAN and m["from"] == "@root"]
        self.assertEqual([m["text"] for m in told],
                         ["[@root] cannot start: its login expired.\nLog in again on the server (claude /login as root), then tap Approve on the retry."])
        evs = [e for e in notify._read() if e["title"].startswith("[@root] cannot start")]
        self.assertEqual([(e["kind"], e["priority"]) for e in evs], [("approval", "urgent")])
        self.assertEqual(rpc("/raid/crew/report", {"id": first["id"], "text": "x", "status": "failed", "node": "vps"}), {"ok": True})   # old node
        self.assertIsNone(crew.claim_privilege("vps", ["root"]))                                 # nothing before his Approve
        [retry] = crew.super_pending()
        self.assertEqual((retry["task"], retry["kind"]), ("free disk space", "start"))
        # he logs in hours later: the retry is still there
        with crew._Priv() as items: items[-1]["ts"] -= 5 * 3600
        crew.decide_super(retry["id"], True)
        second = crew.claim_privilege("vps", ["root"])
        self.assertEqual(second["task"], "free disk space")
        self.assertEqual({i["target"]: i for i in crew.supers()}["root"]["session"], "running")
        # still expired: a session that dies on it is blocked too, with one new retry
        crew.report_privilege(second["id"], "exited without reporting. Last screen:\n  ⎿  Login expired · Please run /login", "failed")
        self.assertEqual([p["task"] for p in crew.super_pending()], ["free disk space"])

    def test_a_blocked_sessions_retry_keeps_what_was_approved_into_it(self):
        crew.request_super("root", "free disk space", by=core.HUMAN, allowed=True)
        rid = crew.claim_privilege("vps", ["root"])["id"]
        more = crew.request_super("root", "also rotate the logs", by="luna")["request"]
        crew.decide_super(more, True)
        crew.super_blocked(rid, "limit")
        [retry] = crew.super_pending()
        self.assertIn("free disk space", retry["task"]); self.assertIn("also rotate the logs", retry["task"])

    def test_node_closes_a_blocked_super_session(self):
        from raidpoint import mobile
        raid = mobile.Raid(core); rpc = lambda path, body: mobile.handle(raid, {"path": path, "body": body})[1]
        self.conf["node"] = {"targets": ["root"]}
        crew.request_super("root", "look", by=core.HUMAN, allowed=True)
        crew.node_tick("vps", rpc); rid = crew.privileges("running")[0]["id"]
        with mock.patch.object(crew, "_progress_transcript", return_value=(["Login expired · Please run /login"], {}, True)):
            did = crew.node_tick("vps", rpc)
        self.assertTrue(any("blocked" in d for d in did), did)
        self.assertNotEqual(core.tmux_local("has-session", "-t", f"=super-root-{rid}").returncode, 0)
        self.assertEqual(list(crew.NODE_DIR.glob("*.json")), [])

    def test_super_progress_is_shaped_like_a_conversation(self):
        core.team_post("_root", "@root", "all", "▸ $ df -h\n▸ ToolSearch {}\nDisk is at 95%.\n\nI will clean docker.\n▸ Read /etc/fstab\n"
                       "still working (no new output for 5 min)", kind="progress")
        c = crew.feed("_root")[-1]
        self.assertEqual(c["type"], "progress")
        self.assertEqual([next(iter(p)) for p in c["parts"]], ["tools", "text", "tools", "note"])
        self.assertEqual(c["parts"][0]["tools"], ["$ df -h", "ToolSearch {}"])
        self.assertEqual(c["parts"][1]["text"], "Disk is at 95%.\n\nI will clean docker.")
        self.assertEqual(c["parts"][1]["display"], {"kind": "text"})

    def test_super_agents_root_and_home(self):
        from raidpoint import mobile
        crew.set_alias("scm", "demo"); crew.enable("demo")
        raid = mobile.Raid(core); rpc = lambda path, body: mobile.handle(raid, {"path": path, "body": body})[1]
        r = crew.request_super("root", "free disk space on the VPS", "disk at 95%", 30, by=crew.LEADER, project="demo")
        self.assertEqual(r["status"], "pending")
        self.assertIn("Approve or Decline", core.team_read("_root")[-1]["text"])
        crew.ensure_leader("demo"); time.sleep(0.5)
        os.environ["TMUX_PANE"] = crew._leader_pane("demo")["id"]
        try:
            with self.assertRaises(PermissionError): crew.chat("demo", "/allow @root")          # a leader cannot
        finally:
            del os.environ["TMUX_PANE"]
        self.assertIn("allowed @root", crew.chat(crew.super_channel("root"), "/allow @root"))   # Kleber
        self.conf["node"] = {"targets": ["pc"], "folders": [str(self.tmp)]}
        self.assertEqual(crew.node_tick("pc-node", rpc), [])                                    # a PC node does not take it
        self.conf["node"] = {"targets": ["root"]}
        did = crew.node_tick("vps-root", rpc); self.assertTrue(any("@root started" in d for d in did), did)
        rid = crew.privileges("running")[0]["id"]; sess = f"super-root-{rid}"
        self.assertEqual(crew.chat(crew.super_channel("root"), "check /var/log first"), "to @root")
        crew.node_tick("vps-root", rpc); time.sleep(0.5)
        screen = core.tmux_local("capture-pane", "-p", "-t", f"={sess}:").stdout
        self.assertIn("check /var/log first", screen)                                            # Kleber's message reached it
        crew.node_report(rid, "DONE: removed old docker images, 40 GB free")
        did = crew.node_tick("vps-root", rpc); self.assertTrue(any("completed" in d for d in did))
        self.assertIn("[session completed]", core.team_read("_root")[-1]["text"])
        self.assertNotEqual(core.tmux_local("has-session", "-t", f"={sess}").returncode, 0)    # the session is over
        self.assertIn("allowed for 5 min", crew.chat(crew.GENERAL, "/super home 5 tidy my Downloads folder"))  # Kleber, directly
        self.conf["node"] = {"targets": ["home"]}
        crew.node_tick("home-node", rpc); st = json.loads(next(crew.NODE_DIR.glob("*.json")).read_text())
        st["deadline"] = time.time() - 1; core.write_json_atomic(crew.NODE_DIR / f"{st['id']}.json", st)
        did = crew.node_tick("home-node", rpc); self.assertTrue(any("expired" in d for d in did), did)   # time limit
        # the lists show both: which machine serves each, online, the session state
        sup = {x["target"]: x for x in crew.supers()}
        self.assertTrue(sup["home"]["node"] and sup["home"]["online"]); self.assertEqual(sup["home"]["session"], "")
        # Kleber typing in an idle #home starts it (that is his /allow); Luna or a leader cannot do that
        self.assertIn("@home starts for 60 min", crew.chat(crew.super_channel("home"), "organize my home folder"))
        self.assertEqual({x["target"]: x for x in crew.supers()}["home"]["session"], "allowed")
        self.assertEqual(crew.chat(crew.super_channel("home"), "and the Downloads too"), "to @home")    # now it talks to it
        with self.assertRaises(ValueError): crew.chat(crew.super_channel("root"), "hi", who="luna")     # not Kleber: no start

if __name__ == "__main__":
    unittest.main()
