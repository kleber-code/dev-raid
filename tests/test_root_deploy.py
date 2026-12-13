"""Root deploy runner: gh, the deploy script and the hub are all fake. Nothing is ever deployed."""
import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import json, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401  (own temp home, before raidpoint)
from raidpoint import core, crew, root_deploy as rd   # noqa: E402

OLD, NEW = "a" * 40, "b" * 40


class Fake:
    """gh + satela-deploy in memory; every command is recorded"""
    def __init__(self):
        self.calls = []; self.head = NEW; self.live = OLD; self.status = "ahead"
        self.runs = [{"name": "ci", "status": "completed", "conclusion": "success"}]
        self.files = [{"filename": "apps/x/views.py", "status": "modified"}]
        self.code, self.output = 0, "OK: bbbbbbb no ar"

    def run(self, argv, timeout=120, keep=20000):
        if argv[0].endswith("runuser"): argv = argv[4:]
        self.calls.append(argv)
        if argv[0] == "gh":
            path = argv[2]
            if "check-runs" in path: out = {"total_count": len(self.runs), "check_runs": self.runs}
            elif "/compare/" in path:
                out = {"status": self.status, "files": self.files, "subjects": ["one", "two", "three", "four"]}
            else: out = {"sha": self.head}
            return 0, json.dumps(out)
        if argv[1] == "status": return 0, f"== no ar: {self.live[:7]} | .env: {self.live[:7]} | alvo: x"
        return self.code, self.output

    def deploys(self): return [c for c in self.calls if c[1] == "publicar"]


class RootDeploy(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.tmp = Path(tmp.name)
        self.conf = {"root_deploy": {"satela": {"enabled": True}}, "node": {"targets": ["root"]}}
        self.fake = Fake(); self.sent = []
        for target, name, value in (
                (core, "DATA", self.tmp), (core, "HOME", self.tmp), (core, "EVENTS", self.tmp / "ev.jsonl"),
                (core, "load_config", lambda: self.conf), (rd, "_run", self.fake.run),
                (crew, "hub_rpc", lambda hub, path, body: self.sent.append(body))):
            p = mock.patch.object(target, name, value); p.start(); self.addCleanup(p.stop)
        rd._children.clear()

    def check(self, **kw): return rd.check("satela", "local:suna-dev", **kw)
    def texts(self): return [m["text"] for m in self.sent]

    def test_off_by_default_and_disabled_does_nothing(self):
        self.conf["root_deploy"] = {}
        self.assertIs(rd.jobs()["satela"]["enabled"], False); self.assertIs(rd.DEFAULTS["enabled"], False)
        with mock.patch.object(subprocess, "Popen") as popen:
            rd.node_hook("local:suna-dev"); self.assertEqual(rd.cli(["tick", "satela"]), 0)
            popen.assert_not_called()
        self.assertEqual(self.fake.calls, [])

    def test_non_root_node_does_nothing(self):
        self.conf["node"] = {"targets": ["pc"]}
        with mock.patch.object(subprocess, "Popen") as popen:
            rd.node_hook("local:suna-dev"); popen.assert_not_called()
        self.assertEqual(rd.cli(["now", "satela"]), 1); self.assertIn("only the root node", self.check())
        self.assertEqual(self.fake.calls, [])

    def test_hook_starts_one_child_per_interval(self):
        with mock.patch.object(subprocess, "Popen") as popen:
            popen.return_value.poll.return_value = None
            rd.node_hook("local:suna-dev"); rd.node_hook("local:suna-dev")
        self.assertEqual(popen.call_count, 1); self.assertIn("tick", popen.call_args[0][0])

    def test_no_checks_waits_and_says_why_once(self):
        self.fake.runs = []
        self.check(); self.check()
        self.assertEqual(self.fake.deploys(), []); self.assertEqual(len(self.sent), 1)
        self.assertIn("no GitHub checks", self.texts()[0])

    def test_red_checks_wait_and_pending_is_quiet(self):
        self.fake.runs = [{"name": "ci", "status": "in_progress", "conclusion": None}]
        self.check(); self.assertEqual(self.sent, [])
        self.fake.runs = [{"name": "ci", "status": "completed", "conclusion": "failure"}]
        self.assertIn("checks failed", self.check()); self.assertEqual(self.fake.deploys(), [])

    def test_migration_waits_and_tells_once(self):
        self.fake.files = [{"filename": "ushka_app/scripts/schema_django.sql", "status": "modified"}]
        self.check(); self.check()
        self.assertEqual(self.fake.deploys(), [])
        self.assertEqual(self.texts(), ["Satela bbbbbbb has a database migration: waiting for Kleber "
                                        "(run: satela-deploy publicar --ref bbbbbbb --com-migracao)"])
        self.assertFalse(self.sent[0]["wake"])
        self.fake.live = NEW                                              # Kleber deployed it by hand
        self.assertIn("up to date", self.check())

    def test_migration_globs_per_job(self):
        c = rd.jobs()["satela"]
        for name, status, hit in (("ushka_app/migrations/0002_x.py", "added", True), ("ushka_app/scripts/a.sql", "added", True),
                                  ("ushka_app/scripts/a.sql", "removed", False), ("docs/sql/a.sql", "added", False),
                                  ("apps/x/migrations/0001.py", "added", False)):
            self.fake.files = [{"filename": name, "status": status}]
            self.assertEqual(bool(rd.diff(c, "", OLD, NEW)[1]), hit, (name, status))
        self.conf["root_deploy"]["satela"]["migration_globs"] = ["db/*"]
        self.fake.files = [{"filename": "db/1.sql", "status": "added"}]
        self.assertTrue(rd.diff(rd.jobs()["satela"], "", OLD, NEW)[1])

    def test_happy_path(self):
        self.assertEqual(self.check(), "deployed bbbbbbb")
        self.assertEqual(self.fake.deploys(), [["/usr/local/sbin/satela-deploy", "publicar", "--ref", NEW]])
        self.assertEqual(self.sent, [{"projeto": "satela", "text": f"Satela deploying {NEW[:12]} (four)", "wake": False},
                                     {"projeto": "satela", "text": "Satela updated to bbbbbbb: four; three; two",
                                      "wake": True}])
        st = rd.state("satela"); self.assertEqual(st["live"], NEW); self.assertNotIn("running", st)
        n = len(self.fake.calls)
        self.assertIn("up to date", self.check()); self.assertEqual(len(self.fake.calls), n + 1)   # only the sha

    def test_failure_reports_and_is_not_retried(self):
        self.fake.code = 1
        self.fake.output = "!! FALHOU: build — voltando para aaaaaaa\nvoltou: aaaaaaa respondendo de novo"
        self.assertIn("failed", self.check())
        self.assertIn("Satela update to bbbbbbb failed:", self.texts()[-1])
        self.assertIn("the script went back to the old version", self.texts()[-1])
        self.assertIn("failed before", self.check()); self.assertEqual(len(self.fake.deploys()), 1)
        self.fake.code = 0
        self.assertIn("deployed", self.check(retry=True))

    def test_failure_that_did_not_go_back_is_said_honestly(self):
        self.fake.code, self.fake.output = 1, "ERRO: há arquivos no servidor que não estão no Git"
        self.check(); self.assertNotIn("went back", self.texts()[-1])
        self.fake.output = "!! FALHOU: rsync — voltando para aaaaaaa"
        self.check(retry=True); self.assertTrue(self.texts()[-1].startswith("URGENT"))

    def test_busy_script_is_tried_again(self):
        self.fake.code, self.fake.output = 1, "ERRO: já há um deploy em andamento"
        self.check(); self.check()
        self.assertEqual(len(self.fake.deploys()), 2)
        self.assertEqual(self.texts(), [f"Satela deploying {NEW[:12]} (four)"])                  # said once

    def test_live_not_behind_the_branch_waits(self):
        self.fake.status = "diverged"
        self.check(); self.assertEqual(self.fake.deploys(), []); self.assertIn("not behind", self.texts()[0])

    def test_protection_flags_are_refused(self):
        self.conf["root_deploy"]["satela"]["command"] = "satela-deploy publicar --ref {sha} --sem-ci"
        self.assertIn("--sem-ci", self.check()); self.assertEqual(self.fake.deploys(), [])

    def test_interrupted_run_is_urgent(self):
        rd.save("satela", {"running": NEW})
        self.check(); self.assertIn("interrupted", self.texts()[0]); self.assertEqual(self.fake.deploys(), [])

    def test_lock(self):
        with rd.lock("satela"):
            with self.assertRaises(rd.Busy): self.check()
        self.assertEqual(self.fake.calls, [])

    def test_unsent_message_stays_in_the_outbox(self):
        with mock.patch.object(crew, "hub_rpc", side_effect=RuntimeError("down")): self.check()
        self.assertEqual(len(rd.state("satela")["outbox"]), 2)                        # the start and the result
        self.check(); self.assertEqual(len(self.sent), 2); self.assertEqual(rd.state("satela")["outbox"], [])

    def test_enable_and_disable_edit_only_that_line(self):
        (self.tmp / "config.toml").write_text('[node]\ntargets = ["root"]\n')
        rd.set_enabled("satela", True); rd.set_enabled("satela", False)
        self.assertEqual((self.tmp / "config.toml").read_text(),
                         '[node]\ntargets = ["root"]\n\n[root_deploy.satela]\nenabled = false\n')

    def test_hub_route_tells_kleber_and_wakes_the_leader(self):
        core_ = mock.Mock(HUMAN="human")
        with mock.patch.object(crew, "project_of", lambda n: n), mock.patch.object(crew, "enabled", lambda p: True), \
                mock.patch.object(crew, "wake") as wake:
            rd.announce(core_, "satela", "Satela updated to bbbbbbb: ping @luna", wake=True)
        self.assertEqual(core_.team_post.call_args_list[0][0][:3], (crew.GENERAL, "root-deploy", "human"))
        self.assertNotIn("@", core_.team_post.call_args_list[0][0][3])
        self.assertEqual(wake.call_args[0][:2], ("satela", "root-deploy"))

    def test_timeout_stops_the_process(self):
        mock.patch.stopall()
        code, out = rd._run([sys.executable, "-c", "print('x', flush=True); import time; time.sleep(30)"], timeout=1)
        self.assertIsNone(code); self.assertIn("x", out)


if __name__ == "__main__":
    unittest.main()
