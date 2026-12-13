"""Luna auto-deploy: docker, git, gh and http are all fake. Nothing real is built, started or stopped."""
import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import copy, io, json, os, subprocess, sys, tarfile, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401  (own temp home, before raidpoint)
from raidpoint import core, crew, luna_deploy as ld, mobile   # noqa: E402

OLD, NEW = "a" * 40, "b" * 40
IMAGE_CONF = {"Env": ["PATH=/usr/bin", "HERMES_PORT=8787"], "User": "suna", "Cmd": ["python", "-m", "hermes_core", "serve"]}
CONTAINER = {
    "Config": {"Image": f"suna-hermes:{OLD[:12]}", "User": "suna", "Cmd": IMAGE_CONF["Cmd"],
               "Env": ["PATH=/usr/bin", "HERMES_PORT=8787", "API_KEY=s3cret", "MULTI=a\nb"]},
    "HostConfig": {"NetworkMode": "bridge", "RestartPolicy": {"Name": "unless-stopped"},
                   "PortBindings": {"8787/tcp": [{"HostIp": "127.0.0.1", "HostPort": "4820"}]}},
    "Mounts": [{"Type": "bind", "Source": "/home/suna/suna-hermes/data", "Destination": "/data", "RW": True}],
    "NetworkSettings": {"Networks": {"bridge": {}}}, "State": {"Running": True}}


REAL_RUN = ld._run


class Fake:
    """docker + git + gh in memory; every command is recorded"""
    def __init__(self):
        self.calls = []; self.envs = {}; self.as_user = set()
        self.containers = {"suna-hermes": copy.deepcopy(CONTAINER)}
        self.head = NEW; self.fail = ""; self.bad_new = False
        self.check_runs = [{"name": "ci", "status": "completed", "conclusion": "success"}]
        self.images = [(NEW[:12], "2026-05"), (OLD[:12], "2026-04"), ("c3", "2026-03"), ("c2", "2026-02"), ("c1", "2026-01")]

    def run(self, argv, timeout=120, **kw):
        if argv[0].endswith("runuser"):                     # git and gh run as the hub's user, docker never
            self.as_user.add(argv[4]); argv = argv[4:]
        if argv[0] == "sh": return REAL_RUN(argv, timeout=timeout, **kw)      # saving the logs: a temp folder
        self.calls.append(argv); out = ""; rc = 0
        if argv[0] == "git":
            if "rev-parse" in argv: out = self.head
            if "log" in argv: out = "Fix the thing (#51)\n"
            if "archive" in argv:
                with tarfile.open(fileobj=kw["stdout"], mode="w") as t:
                    for name in ("hermes_core/Dockerfile", "hermes_core/tests/test_x.py"):
                        i = tarfile.TarInfo(name); i.size = 1; t.addfile(i, io.BytesIO(b"x"))
        elif argv[0] == "gh":
            out = json.dumps({"total_count": len(self.check_runs), "check_runs": self.check_runs} if "check-runs" in argv[2]
                             else {"total_count": 0, "state": "pending"})
        else:
            verb = argv[1]
            if verb == self.fail: rc = 1
            elif verb == "run" and "--rm" in argv: rc = 1 if self.fail == "tests" else 0
            elif verb in ("container", "image"):
                name = argv[3]
                if verb == "image": out = json.dumps([{"Config": IMAGE_CONF}])
                elif name in self.containers: out = json.dumps([self.containers[name]])
                else: rc = 1
            elif verb == "stop": self.containers[argv[-1]]["State"]["Running"] = False
            elif verb == "start": self.containers[argv[-1]]["State"]["Running"] = True
            elif verb == "rename": self.containers[argv[3]] = self.containers.pop(argv[2])
            elif verb == "rm": self.containers.pop(argv[-1], None)
            elif verb == "run":
                self.envs = kw["env"]; new = copy.deepcopy(CONTAINER)
                new["Config"]["Image"] = next(x for x in argv if x.startswith("suna-hermes:")); self.containers["suna-hermes"] = new
            elif verb == "images": out = "".join(f"{t}\t{d}\n" for t, d in self.images)
            elif verb == "logs" and "--timestamps" in argv:
                out = "2026-05-01T00:00:00Z key s3cret token sk-abcdefghijklmnopqrstuv " + self.image()
            elif verb == "logs":
                if self.bad_new and self.image() != f"suna-hermes:{OLD[:12]}": out = "Traceback (most recent call last)"
        return subprocess.CompletedProcess(argv, rc, out, "boom" if rc else "")

    def image(self): return self.containers["suna-hermes"]["Config"]["Image"]
    def verbs(self): return [c[1] for c in self.calls if c[0] == "docker"]


class LunaDeploy(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.tmp = Path(tmp.name)
        self.conf = {"luna_deploy": {"enabled": True, "repo": "/repo", "run_as": ""}, "node": {"targets": ["root"]}}
        self.fake = Fake(); self.sent = []
        for target, name, value in (
                (core, "DATA", self.tmp), (core, "HOME", self.tmp), (core, "EVENTS", self.tmp / "ev.jsonl"),
                (core, "load_config", lambda: self.conf), (ld, "_run", self.fake.run), (ld, "_health", lambda url: True),
                (ld, "HEALTH_WAIT_S", 0), (ld, "HEALTH_TRIES", 2),
                (ld, "HEAVY_LOCK", str(self.tmp / "heavy.lock")),   # the real one is held when the suite runs under `devraid heavy`
                (crew, "hub_rpc", lambda hub, path, body: self.sent.append(body["text"]))):
            p = mock.patch.object(target, name, value); p.start(); self.addCleanup(p.stop)

    def check(self, **kw): return ld.check("local:suna-dev", **kw)
    def untouched(self):
        self.assertNotIn("stop", self.fake.verbs()); self.assertEqual(self.fake.image(), f"suna-hermes:{OLD[:12]}")

    def test_disabled_or_not_root_never_runs(self):
        with mock.patch.object(subprocess, "Popen") as popen:
            for section, targets in (({"enabled": False}, ["root"]), ({"enabled": True}, ["pc"])):
                self.conf.update(luna_deploy=section, node={"targets": targets}); ld._child.update(proc=None, last=0)
                ld.node_hook("local:suna-dev"); ld.cli(["tick"])
            popen.assert_not_called()
        self.assertEqual(self.fake.calls, [])
        self.assertFalse(ld.DEFAULTS["enabled"])

    def test_hook_starts_one_child_per_interval(self):
        ld._child.update(proc=None, last=0)
        with mock.patch.object(subprocess, "Popen") as popen:
            popen.return_value.poll.return_value = None
            ld.node_hook("local:suna-dev"); ld.node_hook("local:suna-dev")
        self.assertEqual(popen.call_count, 1); self.assertIn("tick", popen.call_args[0][0])

    def test_same_sha(self):
        self.fake.head = OLD
        self.assertIn("up to date", self.check()); self.untouched(); self.assertNotIn("build", self.fake.verbs())

    def test_checks_failing_or_missing_say_once(self):
        self.conf["luna_deploy"]["allow_no_checks"] = False                  # strict mode: no CI = no deploy
        for runs in ([{"name": "ci", "status": "completed", "conclusion": "failure"}], []):
            self.fake.check_runs = runs; self.sent.clear()
            self.check(); self.check()
            self.untouched(); self.assertNotIn("build", self.fake.verbs()); self.assertEqual(len(self.sent), 1)
        self.assertIn("no GitHub checks", self.sent[0])

    def test_a_repo_without_ci_deploys_by_default_but_red_ci_never_does(self):
        self.fake.check_runs = []                                               # no CI: the image tests decide
        self.assertEqual(self.check(), f"deployed {NEW[:7]}")

    def test_checks_pending_waits_quietly(self):
        self.fake.check_runs = [{"name": "ci", "status": "in_progress", "conclusion": None}]
        self.assertIn("still running", self.check()); self.assertEqual(self.sent, []); self.untouched()

    def test_happy_path_order_and_message(self):
        self.assertEqual(self.check(), f"deployed {NEW[:7]}")
        steps = [c[1] if c[0] == "docker" else "archive" for c in self.fake.calls
                 if (c[0] == "docker" and c[1] in ("build", "run", "stop", "rename", "rmi")) or "archive" in c]
        self.assertEqual(steps, ["archive", "build", "run", "stop", "rename", "run", "rmi", "rmi"])
        self.assertEqual(list(self.fake.containers), ["suna-hermes"])
        self.assertEqual(ld.state()["live"], NEW); self.assertEqual(ld.state()["previous"], OLD[:12])
        self.assertEqual(self.fake.as_user, {"git", "gh"})
        self.assertEqual(self.sent, [f"Luna deploying {NEW[:12]} (Fix the thing (#51))",
                                     f"Luna updated to {NEW[:7]} (Fix the thing (#51))."])

    def logs(self): return sorted((self.tmp / "crew/suna-v2/container-logs").glob("*.log"))

    def test_logs_saved_masked_before_the_swap(self):
        folder = self.tmp / "crew/suna-v2/container-logs"; folder.mkdir(parents=True)
        for i in range(12): (folder / f"old{i:02}.log").write_text("x"); os.utime(folder / f"old{i:02}.log", (i, i))
        self.check()
        new = [f for f in self.logs() if f.name.startswith(f"suna-hermes-{OLD[:12]}-")]
        self.assertEqual(len(new), 1); self.assertEqual(new[0].stat().st_mode & 0o777, 0o600)
        self.assertNotIn("s3cret", new[0].read_text()); self.assertNotIn("sk-abc", new[0].read_text())
        self.assertEqual(len(self.logs()), 10); self.assertFalse((folder / "old02.log").exists())
        calls = [c[1] for c in self.fake.calls if c[0] == "docker"]
        self.assertLess(calls.index("logs"), calls.index("stop"))

    def test_logs_of_the_failed_version_are_kept_too(self):
        self.fake.bad_new = True; self.check()
        self.assertEqual({f.name.split("-")[2] for f in self.logs()}, {OLD[:12], NEW[:12]})

    def test_logs_that_cannot_be_saved_never_block(self):
        (self.tmp / "crew").write_text("in the way")
        self.assertEqual(self.check(), f"deployed {NEW[:7]}")

    def test_tests_run_without_production_data(self):
        self.check()
        test = next(c for c in self.fake.calls if c[:3] == ["docker", "run", "--rm"])
        self.assertNotIn("/home/suna", " ".join(test)); self.assertNotIn("API_KEY", " ".join(test))

    def test_pytest_failure_stops_before_swap(self):
        self.fake.fail = "tests"
        self.assertIn("failed at tests", self.check()); self.untouched()
        self.assertIn("failed at tests; Luna stays on", self.sent[-1])
        n = len(self.fake.calls)
        self.assertIn("failed before", self.check()); self.assertNotIn("build", [c[1] for c in self.fake.calls[n:]])
        self.fake.fail = ""
        self.assertIn("deployed", self.check(retry=True))

    def test_unhealthy_rolls_back(self):
        self.fake.bad_new = True
        self.assertIn("failed at health check", self.check())
        self.assertEqual(self.fake.image(), f"suna-hermes:{OLD[:12]}")
        self.assertTrue(self.fake.containers["suna-hermes"]["State"]["Running"])
        self.assertEqual(list(self.fake.containers), ["suna-hermes"])
        self.assertIn(["docker", "update", "--restart", "unless-stopped", "suna-hermes"], self.fake.calls)
        self.assertEqual(ld.state()["failed"], NEW); self.assertNotIn("swapping", ld.state())
        self.assertIn("went back to", self.sent[-1])

    def test_run_command_fails_rolls_back(self):
        real = self.fake.run
        def run(argv, **kw):
            if argv[:3] == ["docker", "run", "-d"]: return subprocess.CompletedProcess(argv, 1, "", "port is taken")
            return real(argv, **kw)
        with mock.patch.object(ld, "_run", run): self.assertIn("failed at start", self.check())
        self.assertEqual(self.fake.image(), f"suna-hermes:{OLD[:12]}")
        self.assertTrue(self.fake.containers["suna-hermes"]["State"]["Running"])

    def test_interrupted_swap_is_recovered(self):
        self.fake.containers = {"suna-hermes-previous": copy.deepcopy(CONTAINER)}
        ld.save({"swapping": {"sha": NEW, "tag": f"suna-hermes:{NEW[:12]}", "old": OLD[:12], "restart": "unless-stopped"}})
        self.check()
        self.assertEqual(self.fake.image(), f"suna-hermes:{OLD[:12]}"); self.assertIn("interrupted", self.sent[0])

    def test_flags_come_from_inspect(self):
        self.check()
        argv = next(c for c in self.fake.calls if c[:3] == ["docker", "run", "-d"])
        line = " ".join(argv)
        for part in ("--name suna-hermes", "--network bridge", "--restart unless-stopped", "-p 127.0.0.1:4820:8787/tcp",
                     "-v /home/suna/suna-hermes/data:/data", "-e API_KEY", "-e MULTI"):
            self.assertIn(part, line)
        self.assertNotIn("s3cret", line); self.assertNotIn("HERMES_PORT", line); self.assertNotIn("--user", argv)
        self.assertEqual(self.fake.envs["API_KEY"], "s3cret"); self.assertEqual(self.fake.envs["MULTI"], "a\nb")

    def test_unsupported_settings_stop_early(self):
        self.fake.containers["suna-hermes"]["HostConfig"]["Privileged"] = True
        self.assertIn("failed at settings", self.check()); self.untouched(); self.assertNotIn("build", self.fake.verbs())

    def test_prune_keeps_three(self):
        gone = ld.prune(ld.conf(), [NEW[:12], OLD[:12]])
        self.assertEqual(gone, ["c2", "c1"])
        gone = ld.prune(ld.conf(), ["c1", "c2"])                   # live and previous stay, even when old
        self.assertEqual(gone, [OLD[:12], "c3"])

    def test_lock(self):
        with ld.lock():
            with self.assertRaises(ld.Busy): self.check()
            self.assertEqual(ld.cli(["now"]), 1)
        self.assertEqual(self.fake.calls, [])

    def test_message_kept_until_the_hub_takes_it(self):
        with mock.patch.object(crew, "hub_rpc", side_effect=RuntimeError("hub down")): ld.post("local:suna-dev", "hello")
        self.assertEqual(ld.state()["outbox"], ["hello"])
        ld.flush("local:suna-dev")
        self.assertEqual((self.sent, ld.state()["outbox"]), (["hello"], []))

    def test_hub_route_posts_to_channel_and_kleber(self):
        posts = []
        with mock.patch.object(core, "load_projects", lambda: {"dev-raid": {}}), \
             mock.patch.object(core, "team_post", lambda p, f, to, text, kind="msg": posts.append((p, to, text))):
            code, _ = mobile.handle(mobile.Raid(core), {"path": "/raid/node/post", "body": {"projeto": "dev-raid", "text": "hi @luna"}})
        self.assertEqual(code, 200)
        self.assertEqual(posts, [("dev-raid", "all", "hi luna"), (crew.GENERAL, "human", "hi luna")])

    def test_enable_disable_keep_the_node_lists(self):
        import tomllib
        f = self.tmp / "config.toml"
        f.write_text('[node]\ntargets = ["root"]\n\n[luna_deploy]\nenabled = false\n\n[x]\nenabled = false\n')
        self.assertEqual(ld.cli(["enable", "--repo", "/srv/suna-v2"]), 0)
        got = tomllib.loads(f.read_text())
        self.assertEqual(got["node"]["targets"], ["root"]); self.assertFalse(got["x"]["enabled"])
        self.assertEqual(got["luna_deploy"], {"enabled": True, "repo": "/srv/suna-v2"})
        ld.cli(["disable"]); self.assertFalse(tomllib.loads(f.read_text())["luna_deploy"]["enabled"])


if __name__ == "__main__":
    unittest.main()
