"""Team and review (raidpoint/review.py): typed worker reports with evidence and diffstat, checks with retry, review
workers, variants (compare / pick), the diff + comment + notification web routes, VAPID signing in pure stdlib and the
GitHub triggers (a fake `gh` on PATH). Private tmux + temp data; the agents are harmless shell commands (cmd: links)."""
import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import json, os, subprocess, sys, tempfile, threading, time, unittest, urllib.error, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401  (own temp home, before raidpoint)
from raidpoint import core, crew, review, tools, web, webpush   # noqa: E402

def git(d, *a):
    return subprocess.run(["git", "-C", d, "-c", "user.email=t@t", "-c", "user.name=t", *a], capture_output=True, text=True, check=True).stdout

class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="devraid-review-"))
        names = ("TMUX", "PROJ", "CFG", "DATA", "TEAMDIR", "TASKDIR", "LIVE", "EVENTS", "REQDIR", "load_config", "PLAN_FILE", "BRIEFING_DIR", "MEMDIR")
        saved = {k: getattr(core, k) for k in names}
        cs = {k: getattr(crew, k) for k in ("LOCKS", "ROSTER", "CREWDIR", "PRIV", "NODES", "REVIEWS")}
        self.addCleanup(lambda: ([setattr(core, k, v) for k, v in saved.items()], [setattr(crew, k, v) for k, v in cs.items()]))
        core.TMUX = ["tmux", "-L", f"devraid-test-review-{os.getpid()}-{id(self)}", "-f", "/dev/null"]
        core.PROJ = self.tmp / "projects.json"; core.CFG = self.tmp; core.DATA = self.tmp; core.PLAN_FILE = self.tmp / "plan.json"
        for k, sub in (("TEAMDIR", "team"), ("TASKDIR", "tasks"), ("BRIEFING_DIR", "briefing"), ("MEMDIR", "memory"), ("REQDIR", "req")):
            d = self.tmp / sub; d.mkdir(); setattr(core, k, d)
        core.LIVE = self.tmp / "live.json"; core.EVENTS = self.tmp / "ev.jsonl"
        crew.LOCKS = self.tmp / "locks.json"; crew.ROSTER = self.tmp / "crew.json"; crew.CREWDIR = self.tmp / "crew"
        crew.NODES = crew.CREWDIR / "nodes.json"; crew.REVIEWS = crew.CREWDIR / "reviews.json"; crew.PRIV = crew.CREWDIR / "privileges.json"
        self.conf = {"crew": {"leader": ["cmd:cat"], "worker": ["cmd:cat"], "thinker": ["cmd:echo"]}}
        core.load_config = lambda: self.conf
        self.dir = str(self.tmp / "w"); os.mkdir(self.dir)
        git(self.dir, "init", "-q", "-b", "main"); Path(self.dir, "app.py").write_text("print('hi')\n")
        git(self.dir, "add", "."); git(self.dir, "commit", "-q", "-m", "i")
        core.update_projects(lambda db: db.__setitem__("demo", {"dir": self.dir}))
        crew.set_alias("dm", "demo")
        self.addCleanup(lambda: subprocess.run(core.TMUX + ["kill-server"], capture_output=True))

    def work(self, d, name="feature.txt", text="one\ntwo\n"):
        Path(d, name).write_text(text); git(d, "add", "."); git(d, "commit", "-q", "-m", f"add {name}")

    def as_worker(self, w, tool, args):
        os.environ["TMUX_PANE"] = w["pane"]
        try: return tools.TOOLS[tool][2]({"project": "demo", **args})
        finally: del os.environ["TMUX_PANE"]


class Reports(Base):
    def test_task_report_records_evidence_and_diffstat(self):
        w = crew.spawn_worker("demo", "add the feature", "feat", by="Lead"); time.sleep(0.3)
        self.work(w["dir"])
        with self.assertRaises(ValueError): tools.TOOLS["task_report"][2]({"project": "demo", "status": "done", "result": "x"})  # not a worker
        with self.assertRaises(ValueError): self.as_worker(w, "task_report", {"status": "great", "result": "x"})
        r = self.as_worker(w, "task_report", {"status": "done", "result": "added feature.txt",
                                              "evidence": ["python3 -m unittest: 12 ok"], "next": "->"})
        self.assertEqual(r["result"], "completed")
        res = crew.results("demo")[-1]
        self.assertEqual(res["report"]["evidence"], ["python3 -m unittest: 12 ok"])
        self.assertEqual((res["diff"]["base"], res["diff"]["files_changed"], res["diff"]["added"]), ("main", 1, 2))
        self.assertIn("feature.txt", res["diff"]["diffstat"])
        told = next(i["text"] for i in crew.inbox("demo") if "[worker" in i["text"])
        self.assertIn("evidence: python3 -m unittest: 12 ok", told); self.assertIn("diff vs main: 1 files, +2 -0", told)

    def test_a_worker_that_exits_gets_a_synthesized_report(self):
        w = crew.spawn_worker("demo", "half a job", "half", by="Lead"); time.sleep(0.3)
        self.work(w["dir"], "half.txt", "x\n")
        core.run_tmux("demo", "kill-pane", "-t", w["pane"]); time.sleep(0.3)
        crew.enable("demo"); crew.supervise("demo")
        res = crew.results("demo")[-1]
        self.assertEqual(res["status"], "failed"); self.assertTrue(res["report"]["synthesized"])
        self.assertEqual(res["diff"]["files_changed"], 1)

    def test_old_done_text_still_counts(self):
        w = crew.spawn_worker("demo", "typo", "typo", by="Lead"); time.sleep(0.3)
        r = self.as_worker(w, "team_post", {"to": "Lead", "text": "BLOCKED: no access to the API"})
        self.assertEqual(r["result"], "blocked")
        self.assertTrue(crew.results("demo")[-1]["report"]["legacy"])

    def test_checks_fail_go_back_to_the_worker_then_pass(self):
        core.update_projects(lambda db: db["demo"].update(checks=["test -f ok.txt || (echo 'missing ok.txt'; exit 3)"], max_check_retries=1))
        w = crew.spawn_worker("demo", "make ok", "ok", by="Lead"); time.sleep(0.3)
        r = self.as_worker(w, "task_report", {"status": "done", "result": "done!"})
        self.assertEqual((r["result"], r["attempt"]), ("checks_failed", 1))
        self.assertIn("missing ok.txt", r["failed"][0]["output"]); time.sleep(0.4)
        self.assertIn("NOT accepted", core.pane_text("demo", w["pane"]))               # typed back into its terminal
        self.assertEqual(crew.results("demo"), [])                                      # nothing recorded yet
        Path(w["dir"], "ok.txt").write_text("ok")
        r = self.as_worker(w, "task_report", {"status": "done", "result": "fixed"})
        self.assertEqual((r["result"], r["checks"]), ("completed", "passed"))
        rp = crew.results("demo")[-1]["report"]
        self.assertEqual((rp["check_retries"], rp["checks"][0]["ok"]), (1, True))

    def test_checks_out_of_retries_record_partial(self):
        self.conf["crew"].update(checks=["false"], max_check_retries=0)                 # [crew] defaults
        w = crew.spawn_worker("demo", "x", "x", by="Lead"); time.sleep(0.3)
        r = self.as_worker(w, "task_report", {"status": "done", "result": "done"})
        self.assertEqual(r["result"], "partial")
        res = crew.results("demo")[-1]
        self.assertTrue(res["report"]["checks_failed"]); self.assertIn("FAILED `false`", crew._result_text(res))


class Reviews(Base):
    def test_review_worker_returns_a_verdict(self):
        git(self.dir, "branch", "agent/thing-1"); git(self.dir, "checkout", "-q", "agent/thing-1")
        self.work(self.dir, "thing.txt"); git(self.dir, "checkout", "-q", "main")
        with self.assertRaises(ValueError): tools.TOOLS["spawn_worker"][2]({"project": "demo", "task": "", "review_of": "no/such"})
        w = tools.TOOLS["spawn_worker"][2]({"project": "demo", "task": "", "review_of": "agent/thing-1"}); time.sleep(0.3)
        info = crew.roster()["demo"][w["name"]]
        self.assertEqual((info["kind"], info["review_of"]), ("review", "agent/thing-1"))
        with self.assertRaises(ValueError): self.as_worker(w, "task_report", {"status": "done", "result": "x", "verdict": "meh"})
        self.as_worker(w, "task_report", {"status": "done", "result": "one bug", "verdict": "changes_requested",
                                          "changes": ["thing.txt:2 — two is wrong"]})
        told = next(m["text"] for m in core.team_read("demo", limit=100) if m["text"].startswith("[worker"))   # started by you
        self.assertIn("verdict: changes_requested", told); self.assertIn("thing.txt:2 — two is wrong", told)
        self.assertTrue(any("changes_requested" in n["title"] for n in review.notifications()))

    def test_review_mode_worker_reviews_tasks_marked_done(self):
        self.conf["crew"]["review_mode"] = "worker"
        git(self.dir, "branch", "agent/login-1")
        t = core.task_add("demo", "fix login", "human")
        core.task_finish("demo", t["id"], "Lead", "done", "fixed, branch agent/login-1 pushed")
        did = crew.process_reviews()
        self.assertIn("reviews agent/login-1", did[0])
        self.assertTrue(any(m.get("kind") == "review" for m in crew.roster()["demo"].values()))
        t2 = core.task_add("demo", "no branch", "human"); core.task_finish("demo", t2["id"], "Lead", "done", "just talked")
        self.assertIn("no branch", crew.process_reviews()[0])


class Variants(Base):
    def test_variants_compare_and_pick(self):
        with self.assertRaises(ValueError): crew.spawn_variants("demo", "x", 4)
        g = crew.spawn_variants("demo", "speed up the app", 2, by="Lead"); time.sleep(0.3)
        self.assertEqual([v["variant"] for v in g["variants"]], ["A", "B"])
        gs = review.groups()[g["group"]]
        a, b = gs["variants"]
        self.assertIn("MINIMAL", crew.roster()["demo"][b["worker"]]["task"])
        self.work(a["dir"], "a.txt", "1\n2\n3\n"); self.work(b["dir"], "b.txt", "1\n")
        c = review.compare(g["group"])
        self.assertEqual([(v["status"], v["files_changed"], v["added"]) for v in c["variants"]], [("running", 1, 3), ("running", 1, 1)])
        r = tools.TOOLS["worker_control"][2]({"project": "demo", "action": "pick", "group": g["group"], "worker": "B"})
        self.assertEqual((r["picked"], r["removed_worktrees"]), ("B", ["A"]))
        self.assertFalse(os.path.isdir(a["dir"])); self.assertTrue(os.path.isdir(b["dir"]))
        self.assertIn(a["branch"], git(self.dir, "branch", "--list", a["branch"]))     # its branch is kept
        c = review.compare(g["group"])
        self.assertEqual((c["picked"], c["variants"][0]["status"]), ("B", "interrupted"))


class Diffs(Base):
    def test_parse_diff_numbers_lines(self):
        files = review.parse_diff("diff --git a/x.py b/x.py\nindex 1..2 100644\n--- a/x.py\n+++ b/x.py\n@@ -1,2 +1,2 @@\n a\n-b\n+c\n--- d\n")
        self.assertEqual(files[0]["path"], "x.py")
        self.assertEqual([(l["t"], l.get("o"), l.get("n")) for l in files[0]["lines"]],
                         [("@", None, None), (" ", 1, 1), ("-", 2, None), ("+", None, 2), ("-", 3, None)])
        self.assertEqual((files[0]["add"], files[0]["del"]), (1, 2))

    def test_web_diff_comment_and_notifications(self):
        w = crew.spawn_worker("demo", "feature", "feat", by="Lead"); time.sleep(0.3)
        self.work(w["dir"], "big.txt", "x\n" * 50)
        br = crew._git_state(w["dir"])["branch"]
        srv = web.make_server(0, no_auth=True); threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        old = web._projects; web._projects = lambda: ["demo"]; self.addCleanup(setattr, web, "_projects", old)
        base = f"http://127.0.0.1:{srv.server_port}/raid/api/"
        def call(path, body=None, raid=True):
            h = {"Content-Type": "application/json", **({"X-Raid": "1"} if raid else {})} if body is not None else {}
            try:
                with urllib.request.urlopen(urllib.request.Request(base + path, json.dumps(body).encode() if body is not None else None, h)) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e: return e.code, json.loads(e.read())
        st, d = call(f"diff?project=demo&branch={br}")
        self.assertEqual((st, d["base"], d["files"][0]["path"], d["files"][0]["add"]), (200, "main", "big.txt", 50))
        self.assertEqual(call("diff?project=demo&branch=../etc")[0], 400)
        self.assertEqual(call("diff?project=nope&branch=main")[0], 400)
        old_cap = review.DIFF_CAP; review.DIFF_CAP = 60; self.addCleanup(setattr, review, "DIFF_CAP", old_cap)
        self.assertTrue(review.diff("demo", br, cap=60)["truncated"])
        body = {"project": "demo", "branch": br, "file": "big.txt", "line": 3, "comment": "use a constant"}
        self.assertEqual(call("diff-comment", body, raid=False)[0], 403)                 # the X-Raid guard
        st, r = call("diff-comment", body)
        self.assertEqual((st, r["to"], r["text"]), (200, w["name"], "big.txt:3 — use a constant")); time.sleep(0.4)
        self.assertIn("big.txt:3 — use a constant", core.pane_text("demo", w["pane"]).replace("\n", ""))
        crew.stop("demo", w["name"])
        st, r = call("diff-comment", body)                                               # the worker is gone: its leader
        self.assertEqual(r["to"], "@dm"); self.assertTrue(any("big.txt:3" in i["text"] for i in crew.inbox("demo")))
        (core.REQDIR / "abc123.json").write_text(json.dumps({"id": "abc123", "kind": "secret", "project": "demo",
                                                             "detail": "run deploy", "status": "pending", "ts": time.time()}))
        st, n = call("notifications")
        item = next(i for i in n["items"] if i["id"] == "req:abc123")
        self.assertEqual(item["actions"], ["approve", "deny"])
        self.assertEqual(call("notify-answer", {"id": "req:abc123", "ok": True})[1], {"ok": True})
        self.assertEqual(json.loads((core.REQDIR / "abc123.json").read_text())["status"], "approved")
        self.assertEqual(call("notify-answer", {"id": "req:abc123", "ok": True})[0], 400)  # answered already
        self.assertEqual(len(call("push-key")[1]["key"]), 87)                           # 65 bytes, base64url
        self.assertEqual(call("push-subscribe", {"subscription": {"endpoint": "http://evil"}})[0], 400)
        self.assertEqual(call("push-subscribe", {"subscription": {"endpoint": "https://push.example/abc"}})[0], 200)


class Push(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="devraid-push-")); old = core.DATA; core.DATA = self.tmp
        self.addCleanup(setattr, core, "DATA", old)

    def test_p256_matches_the_rfc6979_vector(self):
        x = 0xC9AFA9D845BA75166B5C215767B1D6934E50C3DB36E89B127B8A622B120F6721
        pub = webpush.mul(x)
        self.assertEqual(pub, (0x60FED4BA255A9D31C961EB74C6356D68C049B8923B61FA6CE669622E60F29FB6,
                               0x7903FE1008B8BC99A41AE9E95628BC64F2F1B20C2D7E9F5177A3C294D4462299))
        sig = bytes.fromhex("EFD48B2AACB6A8FD1140DD9CD45E81D69D2C877B56AAF991C34D0EA84EAF3716"
                            "F7CB1C942D657C41D436C7A1B6E29F65F3E900DBB9AFF4064DC4AB2F843ACDA8")
        self.assertTrue(webpush.verify(pub, b"sample", sig))                           # RFC 6979 A.2.5, SHA-256
        mine = webpush.sign(x, b"hello")
        self.assertTrue(webpush.verify(pub, b"hello", mine)); self.assertFalse(webpush.verify(pub, b"hellO", mine))

    def test_vapid_push_and_gone_subscriptions(self):
        d, pub = webpush.keys(); self.assertTrue(webpush.on_curve(pub)); self.assertEqual(webpush.keys()[0], d)  # kept
        webpush.subscribe({"endpoint": "https://push.example/a"}); webpush.subscribe({"endpoint": "https://push.example/gone"})
        seen = []
        def opener(req, timeout=0):
            seen.append(req)
            if req.full_url.endswith("gone"): raise urllib.error.HTTPError(req.full_url, 410, "gone", {}, None)
            class R:
                def __enter__(s): return s
                def __exit__(s, *a): pass
            return R()
        self.assertEqual(webpush.send_all(opener), 1)
        auth = seen[0].headers["Authorization"]
        self.assertTrue(auth.startswith("vapid t=")); self.assertIn(f"k={webpush.public_key()}", auth)
        import base64
        jwt = auth[len("vapid t="):auth.index(",")]; h, b, s = jwt.split(".")
        pad = lambda x: base64.urlsafe_b64decode(x + "=" * (-len(x) % 4))
        self.assertEqual(json.loads(pad(b))["aud"], "https://push.example")
        self.assertTrue(webpush.verify(pub, f"{h}.{b}".encode(), pad(s)))
        self.assertEqual([x["endpoint"] for x in webpush.subscriptions()], ["https://push.example/a"])


FAKE_GH = """#!/bin/sh
case "$1" in
  issue) cat "$GH_FIXTURES/issues.json" ;;
  run) cat "$GH_FIXTURES/runs.json" ;;
  *) echo '[]' ;;
esac
"""

class GitHub(Base):
    def test_issues_and_failed_ci_become_tasks_once(self):
        bindir = self.tmp / "bin"; bindir.mkdir(); (bindir / "gh").write_text(FAKE_GH); os.chmod(bindir / "gh", 0o755)
        fx = self.tmp / "fx"; fx.mkdir()
        (fx / "issues.json").write_text(json.dumps([{"number": 7, "title": "Login breaks", "body": "steps...", "url": "https://gh/i/7"}]))
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        (fx / "runs.json").write_text(json.dumps([
            {"databaseId": 11, "conclusion": "failure", "status": "completed", "displayTitle": "fix x", "workflowName": "CI", "url": "https://gh/r/11", "createdAt": now},
            {"databaseId": 10, "conclusion": "failure", "status": "completed", "displayTitle": "old", "workflowName": "CI", "url": "u", "createdAt": "2020-01-01T00:00:00Z"},
            {"databaseId": 12, "conclusion": "success", "status": "completed", "displayTitle": "ok", "workflowName": "CI", "url": "u", "createdAt": now}]))
        env = {"PATH": f"{bindir}:{os.environ['PATH']}", "GH_FIXTURES": str(fx)}
        old = {k: os.environ.get(k) for k in env}; os.environ.update(env)
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v) for k, v in old.items()])
        self.assertEqual(review.github_tick(force=True), [])                             # crew off: nothing
        crew.enable("demo")
        did = review.github_tick(force=True)
        self.assertEqual(len(did), 2, did)
        titles = [t["title"] for t in core.task_list("demo")]
        self.assertIn("GitHub #7: Login breaks", titles); self.assertTrue(any(t.startswith("CI failed on main: CI — fix x") for t in titles))
        self.assertEqual(len(titles), 2)                                                 # the old failure is not reported
        self.assertTrue(any("gh run view 11" in i["text"] for i in crew.inbox("demo")))  # the leader is told
        self.assertEqual(review.github_tick(), [])                                       # at most every 5 min
        self.assertEqual(review.github_tick(force=True), []); self.assertEqual(len(core.task_list("demo")), 2)  # once


if __name__ == "__main__":
    unittest.main()
