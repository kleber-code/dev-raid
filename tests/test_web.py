"""Web panel (PWA): the Satela login gate (admin / not logged in / logged in but not admin), the X-Raid guard on
writes, the strict CSP, and the API against a private tmux and data folder. A fake Satela answers /console/."""
import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import json, os, shutil, subprocess, sys, tempfile, threading, time, unittest, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from raidpoint import core, web   # noqa: E402

class FakeSatela(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        c = self.headers.get("Cookie", "")
        code = 302 if "sid=admin2" in c else (200 if "sid=admin" in c else (404 if "sid=user" in c else 302))
        self.send_response(code)
        if code == 302: self.send_header("Location", "/console/clientes/" if "sid=admin2" in c else "/login/?next=/console/")
        self.end_headers()

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None

@unittest.skipIf(not shutil.which("tmux"), "needs tmux")
class Web(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sat = ThreadingHTTPServer(("127.0.0.1", 0), FakeSatela)
        threading.Thread(target=cls.sat.serve_forever, daemon=True).start()
    @classmethod
    def tearDownClass(cls): cls.sat.shutdown()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="devraid-web-"))
        names = ("TMUX", "PROJ", "CFG", "DATA", "TEAMDIR", "TASKDIR", "LIVE", "EVENTS", "REQDIR", "load_config")
        saved = {k: getattr(core, k) for k in names}
        self.addCleanup(lambda: [setattr(core, k, v) for k, v in saved.items()])
        core.TMUX = ["tmux", "-L", f"devraid-test-web-{os.getpid()}-{id(self)}", "-f", "/dev/null"]
        core.PROJ = self.tmp / "projects.json"; core.CFG = self.tmp; core.DATA = self.tmp
        for k, sub in (("TEAMDIR", "team"), ("TASKDIR", "tasks"), ("REQDIR", "req")):
            d = self.tmp / sub; d.mkdir(); setattr(core, k, d)
        core.LIVE = self.tmp / "live.json"; core.EVENTS = self.tmp / "ev.jsonl"
        (self.tmp / ".raid-presets-added").touch(); (self.tmp / ".opencode-replaces-aider").touch()
        core.save_agents([{"name": "Echo", "cmd": "cat"}, {"name": "Shell", "cmd": ""}])
        url = f"http://127.0.0.1:{self.sat.server_port}/console/"
        core.load_config = lambda: {"web": {"auth_url": url, "login_url": "https://dash.example/login/?next=/raid/"}}
        web._AUTH.clear()
        self.dir = str(self.tmp / "w"); os.mkdir(self.dir)
        core.update_projects(lambda db: db.__setitem__("alpha", {"dir": self.dir}))
        subprocess.run(core.TMUX + ["new-session", "-d", "-s", core.sess("alpha"), "-c", self.dir, "sleep 300"], check=True)
        self.addCleanup(lambda: subprocess.run(core.TMUX + ["kill-server"], capture_output=True))
        self.srv = web.make_server(0)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.shutdown)
        self.base = f"http://127.0.0.1:{self.srv.server_port}/raid"

    def req(self, path, body=None, cookie="sid=admin", raid=True):
        h = {"Cookie": cookie} if cookie else {}
        if body is not None: h.update({"Content-Type": "application/json", **({"X-Raid": "1"} if raid else {})})
        r = urllib.request.Request(self.base + path, data=json.dumps(body).encode() if body is not None else None, headers=h)
        try:
            with urllib.request.build_opener(NoRedirect).open(r, timeout=10) as res:
                raw = res.read(); return res.status, dict(res.headers), raw
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def j(self, *a, **k):
        code, _, raw = self.req(*a, **k); return code, json.loads(raw or b"{}")

    def test_login_gate(self):
        code, hdr, _ = self.req("/", cookie="")
        self.assertEqual(code, 302); self.assertEqual(hdr["Location"], "https://dash.example/login/?next=/raid/")
        code, body = self.j("/api/state", cookie="")
        self.assertEqual((code, body["error"]), (401, "login")); self.assertIn("login", body)
        self.assertEqual(self.j("/api/state", cookie="sid=user")[0], 403)              # logged in, not an admin
        self.assertEqual(self.j("/api/state", cookie="sid=admin2")[0], 401)            # a redirect is never a pass
        code, hdr, raw = self.req("/")
        self.assertEqual(code, 200); self.assertIn(b"/dev/raid", raw)
        self.assertIn("script-src 'self'", hdr["Content-Security-Policy"]); self.assertNotIn("unsafe-inline", hdr["Content-Security-Policy"])
        self.assertEqual(self.req("/manifest.webmanifest", cookie="")[0], 200)          # the install files are public
        self.assertEqual(self.req("/app.js", cookie="")[0], 302)                        # the app itself is not

    def test_actions_recheck_the_session_every_time(self):
        self.assertEqual(self.j("/api/state")[0], 200)                                  # cached as ok now
        web.check_session.__globals__["_AUTH"]                                          # (same cache)
        orig = FakeSatela.do_GET
        def logged_out(h): h.send_response(302); h.send_header("Location", "/login/"); h.end_headers()
        FakeSatela.do_GET = logged_out
        try:
            self.assertEqual(self.j("/api/task", {"project": "alpha", "title": "x"})[0], 401)   # logout counts at once
        finally:
            FakeSatela.do_GET = orig
        self.assertEqual(core.task_list("alpha"), [])

    def test_writes_need_the_x_raid_header(self):
        code, body = self.j("/api/task", {"project": "alpha", "title": "x"}, raid=False)
        self.assertEqual(code, 403); self.assertEqual(core.task_list("alpha"), [])

    def test_api_flow(self):
        code, st = self.j("/api/state"); self.assertEqual(code, 200)
        self.assertEqual([p["name"] for p in st["projects"]], ["alpha"]); self.assertTrue(st["projects"][0]["on"])
        self.assertEqual(self.j("/api/project?project=nope")[0], 400)
        self.assertEqual(self.j("/api/task", {"project": "alpha", "title": "fix the login"})[0], 200)
        self.assertEqual(self.j("/api/team", {"project": "alpha", "text": "hello agents"})[0], 200)
        code, r = self.j("/api/spawn", {"project": "alpha", "agent": "Echo", "worktree": False, "prompt": ""})
        self.assertEqual(code, 200); pid = r["pane"]; time.sleep(1)
        code, d = self.j("/api/project?project=alpha")
        self.assertEqual(d["tasks"][0]["title"], "fix the login"); self.assertEqual(d["team"][-1]["text"], "hello agents")
        self.assertTrue(next(x for x in d["panes"] if x["id"] == pid)["agent"])
        self.assertEqual(self.j("/api/send", {"project": "alpha", "pane": pid, "text": "ping-from-phone"})[0], 200)
        time.sleep(1)
        code, s = self.j(f"/api/screen?project=alpha&pane={urllib.parse.quote(pid)}")
        self.assertIn("ping-from-phone", s["text"])                                     # seen live on the screen
        shell = next(x for x in d["panes"] if not x["agent"])["id"]
        code, body = self.j("/api/send", {"project": "alpha", "pane": shell, "text": "rm -rf /"})
        self.assertEqual(code, 400); self.assertIn("terminal", body["error"])            # never types into a shell
        self.assertEqual(self.j("/api/key", {"project": "alpha", "pane": pid, "key": "rm"})[0], 400)
        self.assertEqual(self.j("/api/close", {"project": "alpha", "pane": pid})[0], 200)

    def test_approvals(self):
        import uuid
        rid = uuid.uuid4().hex[:10]
        (core.REQDIR / f"{rid}.json").write_text(json.dumps({"id": rid, "kind": "send", "project": "alpha", "detail": "x",
                                                             "status": "pending", "ts": time.time()}))
        self.assertEqual(len(self.j("/api/state")[1]["requests"]), 1)
        self.assertEqual(self.j("/api/approve", {"id": rid, "ok": True})[0], 200)
        self.assertEqual(json.loads((core.REQDIR / f"{rid}.json").read_text())["status"], "approved")

import urllib.parse  # noqa: E402

if __name__ == "__main__":
    unittest.main()
