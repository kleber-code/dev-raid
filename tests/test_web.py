"""Web panel (PWA): the Satela login gate (admin / not logged in / logged in but not admin), the X-Raid guard on
writes, the strict CSP, and the API against a private tmux and data folder. A fake Satela answers /console/."""
import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import json, os, shutil, subprocess, sys, tempfile, threading, time, unittest, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401  (own temp home, before raidpoint)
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
        self.assertEqual(code, 200); self.assertIn(b"dev raid", raw)
        csp = dict(d.strip().split(" ", 1) for d in hdr["Content-Security-Policy"].split(";"))
        self.assertEqual(csp["script-src"], "'self'"); self.assertNotIn("unsafe-inline", hdr["Content-Security-Policy"])
        self.assertEqual(csp["frame-ancestors"], "'none'")
        if (web.UI / web.TERM_PAGE).exists():                                          # the terminal page (xterm.js) alone
            code, hdr, _ = self.req("/" + web.TERM_PAGE)                                 # may use inline styles, in our frame
            csp = dict(d.strip().split(" ", 1) for d in hdr["Content-Security-Policy"].split(";"))
            self.assertEqual((code, csp["style-src"], csp["frame-ancestors"], csp["script-src"]),
                             (200, "'self' 'unsafe-inline'", "'self'", "'self'"))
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

    def test_app_host_login_bridge(self):
        from raidpoint import web
        store = {}
        old = (core.secret_get, core.secret_set); self.addCleanup(lambda: (setattr(core, "secret_get", old[0]), setattr(core, "secret_set", old[1])))
        core.secret_get = lambda p, n: store.get((p, n)); core.secret_set = lambda p, n, v: store.__setitem__((p, n), v) or True
        def get(path, host, cookie=""):
            h = {"Host": host, **({"Cookie": cookie} if cookie else {})}
            r = urllib.request.Request(self.base.replace("/raid", "") + path, headers=h)
            try:
                with urllib.request.build_opener(NoRedirect).open(r, timeout=10) as res: return res.status, dict(res.headers), res.read()
            except urllib.error.HTTPError as e: return e.code, dict(e.headers), e.read()
        app = "raid.satela.com.br"
        code, hdr, _ = get("/", app); self.assertEqual((code, hdr["Location"]), (302, f"https://{app}/auth/start"))
        self.assertEqual(get("/api/state", app)[0], 401)
        code, hdr, _ = get("/auth/start", app); self.assertTrue(hdr["Location"].endswith("/raid/sso"))
        code, hdr, _ = get("/raid/sso", "dashboard.satela.com.br", "sid=user"); self.assertEqual(code, 403)    # not an admin
        code, hdr, _ = get("/raid/sso", "dashboard.satela.com.br", "sid=admin"); self.assertEqual(code, 302)
        cb = hdr["Location"]; self.assertTrue(cb.startswith(f"https://{app}/auth/callback?t="))
        path = cb.split(app, 1)[1]
        code, hdr, _ = get(path, app); self.assertEqual(code, 302)
        cookie = hdr["Set-Cookie"].split(";")[0]
        self.assertIn("HttpOnly", hdr["Set-Cookie"]); self.assertIn("Secure", hdr["Set-Cookie"])
        self.assertEqual(get(path, app)[0], 403)                                  # a pass works once
        self.assertEqual(get("/api/state", app, cookie)[0], 200)                  # the app's own session
        self.assertEqual(get("/api/state", app, cookie + "x")[0], 401)           # tampered
        web.rotate_key(); self.assertEqual(get("/api/state", app, cookie)[0], 401)   # logout-all

    def test_transcribe_goes_to_the_server_model(self):
        from raidpoint import llm
        seen = {}
        old = llm.transcribe; self.addCleanup(setattr, llm, "transcribe", old)
        llm.transcribe = lambda audio, lang="pt-BR", model=None: (seen.update(lang=lang, n=len(audio), model=model), "abre o projeto scm")[1]
        import base64
        code, r = self.j("/api/transcribe", {"audio": base64.b64encode(b"RIFF....WAVEfmt " + b"\0" * 64).decode(), "lang": "pt-BR"})
        self.assertEqual((code, r["text"]), (200, "abre o projeto scm")); self.assertEqual((seen["lang"], seen["model"]), ("pt-BR", llm.STT_MODEL))
        self.assertEqual(self.j("/api/transcribe", {"audio": ""})[0], 400)
        self.assertEqual(self.j("/api/transcribe", {"audio": "x"}, raid=False)[0], 403)      # same guards as every write

    def test_polish_gets_the_project_names(self):
        from raidpoint import llm
        seen = {}
        old = llm.polish; self.addCleanup(setattr, llm, "polish", old)
        llm.polish = lambda text, lang="pt-BR", words=(): (seen.update(text=text, lang=lang, words=words), "limpo")[1]
        code, r = self.j("/api/polish", {"text": "é, o o texto", "lang": "en-US"})
        self.assertEqual((code, r["text"]), (200, "limpo")); self.assertEqual((seen["text"], seen["lang"]), ("é, o o texto", "en-US"))
        self.assertTrue(seen["words"])
        self.assertEqual(self.j("/api/polish", {"text": "x"}, raid=False)[0], 403)

    def test_noise_never_becomes_words(self):
        from raidpoint import llm
        import io
        class FakeOR:
            def __init__(self, *answers, why="stop"): self.answers, self.why, self.asked = list(answers), why, []
            def _open(self, method, path, body=None, **k):
                self.asked.append(body)
                return io.BytesIO(json.dumps({"choices": [{"finish_reason": self.why, "message": {"content": self.answers.pop(0)}}]}).encode())
        for nothing in ("[silence]", "NO_SPEECH", "No speech.", "...", ""):
            self.assertEqual(llm.transcribe("AAAA", client=FakeOR(nothing)), "", nothing)
        self.assertEqual(llm.transcribe("AAAA", client=FakeOR("Luna", "NO_SPEECH")), "")      # short: a second look decides
        self.assertEqual(llm.transcribe("AAAA", client=FakeOR("Sim, pode.", "Sim, pode")), "Sim, pode.")
        long = FakeOR("corrige isso mas não mexe no estoque")
        self.assertEqual(llm.transcribe("AAAA", client=long), "corrige isso mas não mexe no estoque")
        self.assertNotIn("Luna", json.dumps(long.asked))                                      # names in the prompt came back as speech
        with self.assertRaises(llm.LLMError): llm.transcribe("AAAA", client=FakeOR("x", why="content_filter"))

    def test_polish_keeps_the_raw_words_when_in_doubt(self):
        from raidpoint import llm
        import io
        def ask(raw, answer, why="stop"):
            class FakeOR:
                def _open(self, *a, **k):
                    if answer is None: raise llm.LLMError("down")
                    return io.BytesIO(json.dumps({"choices": [{"finish_reason": why, "message": {"content": answer}}]}).encode())
            return llm.polish(raw, client=FakeOR())
        raw = "é, eu queria que, que tu olhasse o o relatório"
        self.assertEqual(ask(raw, "Eu queria que tu olhasse o relatório."), "Eu queria que tu olhasse o relatório.")
        self.assertEqual(ask(raw, None), raw)
        self.assertEqual(ask(raw, "Eu queria que tu", why="length"), raw)
        self.assertEqual(ask(raw, "Claro! " * 40), raw); self.assertEqual(ask(raw, "Ok"), raw); self.assertEqual(ask(raw, ""), raw)
        self.assertEqual(ask("sim, pode", "other"), "sim, pode")                              # nothing to clean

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

    def test_models_panel(self):
        from unittest import mock
        from raidpoint import crew, models
        st, v = self.j("/api/models"); self.assertEqual((st, v["mode"], v["all"]), (200, "", {}))
        self.assertEqual([m["id"] for m in v["modes"]], list(models.MODES))
        st, v = self.j("/api/models", {"mode": "sonnet"}); self.assertEqual((st, v["mode"]), (200, "sonnet"))
        st, v = self.j("/api/models", {"tier": "worker", "link": "claude:haiku"})
        self.assertEqual((st, v["mode"], v["all"]["worker"]), (200, "custom", "claude:haiku"))
        st, _ = self.j("/api/models", {"tier": "leader", "link": "claude:opus", "project": "alpha"}); self.assertEqual(st, 200)
        self.assertEqual(crew.chain("leader", "alpha")[0], "claude:opus")
        st, _ = self.j("/api/models", {"tier": "leader", "link": "", "project": "alpha"}); self.assertEqual(models.load()["projects"], {})
        for bad in ({"mode": "turbo"}, {"tier": "leader", "link": "x; rm"}, {"tier": "boss", "link": "opus"}, {"tier": "leader", "link": "opus", "project": "nope"}):
            self.assertEqual(self.req("/api/models", bad)[0], 400, bad)
        with mock.patch.object(crew, "is_human", return_value=False): self.assertEqual(self.req("/api/models", {"mode": "best"})[0], 403)
        self.assertEqual(self.req("/api/models", {"mode": "best"}, raid=False)[0], 403)
        self.assertEqual(models.load()["all"]["worker"], "claude:haiku")

    def test_approvals(self):
        import uuid
        rid = uuid.uuid4().hex[:10]
        (core.REQDIR / f"{rid}.json").write_text(json.dumps({"id": rid, "kind": "send", "project": "alpha", "detail": "x",
                                                             "status": "pending", "ts": time.time()}))
        self.assertEqual(len(self.j("/api/state")[1]["requests"]), 1)
        self.assertEqual(self.j("/api/approve", {"id": rid, "ok": True})[0], 200)
        self.assertEqual(json.loads((core.REQDIR / f"{rid}.json").read_text())["status"], "approved")

    # ------------------------------------------------------------ the leader, live (transcript) and interrupt
    def test_live_and_interrupt(self):
        import re as _re
        old = os.environ.get("CLAUDE_CONFIG_DIR"); os.environ["CLAUDE_CONFIG_DIR"] = str(self.tmp / "claude")
        self.addCleanup(lambda: os.environ.__setitem__("CLAUDE_CONFIG_DIR", old) if old else os.environ.pop("CLAUDE_CONFIG_DIR", None))
        code, r = self.j("/api/live?project=alpha")
        self.assertEqual((code, r["events"], r["state"]), (200, [], "none"))
        self.assertEqual(self.j("/api/live?project=nope")[0], 400)
        self.assertEqual(self.j("/api/live?project=alpha", cookie="")[0], 401)               # same login as every /api
        d = self.tmp / "claude" / "projects" / _re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(self.dir)); d.mkdir(parents=True)
        fix = (ROOT / "tests" / "fixtures" / "live" / "done.jsonl").read_text().replace("/PROJECT", os.path.realpath(self.dir))
        (d / "s.jsonl").write_text(fix)
        code, r = self.j("/api/live?project=alpha&offset=0")
        self.assertEqual((code, r["transcript"], r["state"]), (200, "s.jsonl", "waiting"))
        self.assertEqual([e["kind"] for e in r["events"]], ["user", "diff", "tool_result", "text"])
        code, r2 = self.j(f"/api/live?project=alpha&offset={r['offset']}&transcript=s.jsonl")
        self.assertEqual((r2["events"], r2["reset"]), ([], False))
        self.assertEqual(next(p for p in self.j("/api/overview")[1]["projects"] if p["project"] == "alpha")["live"], "waiting")
        # interrupt: Escape into the leader's pane (a private tmux; the leader here is `cat -v`, which shows ^[)
        code, body = self.j("/api/interrupt", {"project": "alpha"})
        self.assertEqual(code, 400); self.assertIn("asleep", body["error"])
        core.run_tmux("alpha", "split-window", "-t", core.tgt("alpha"), "-c", self.dir, "cat -v")
        pid = max(core.list_panes("alpha"), key=lambda x: int(x["id"][1:]))["id"]
        core.run_tmux("alpha", "select-pane", "-t", pid, "-T", "Lead")
        self.assertEqual(self.j("/api/interrupt?project=alpha", {}, raid=False)[0], 403)  # same write guard
        code, body = self.j("/api/interrupt?project=alpha", {})                            # ?project= works too
        self.assertEqual((code, body["pane"]), (200, pid))
        core.run_tmux("alpha", "send-keys", "-t", pid, "Enter"); time.sleep(0.5)
        self.assertIn("^[", core.run_tmux("alpha", "capture-pane", "-p", "-t", pid).stdout)

    # ------------------------------------------------------------ images pasted in the web app
    PNG =b"\x89PNG\r\n\x1a\n" + b"\x00" * 64

    def test_upload_saves_inside_the_project(self):
        data = base64.b64encode(self.PNG).decode()
        code, r = self.j("/api/upload", {"project": "alpha", "name": "../../etc/pass wd.png", "data": data})
        self.assertEqual(code, 200, r)
        self.assertTrue(r["path"].startswith(".raid/uploads/")); self.assertTrue(r["path"].endswith("-pass-wd.png"))
        f = Path(r["abs"]); self.assertEqual(f.read_bytes(), self.PNG)
        self.assertEqual(f.parent, Path(self.dir).resolve() / ".raid" / "uploads")
        self.assertEqual((f.parent / ".gitignore").read_text(), "*\n")                  # never committed by accident
        code, r2 = self.j("/api/upload", {"project": "alpha", "name": "shot.png", "data": "data:image/png;base64," + data})
        self.assertEqual(code, 200); self.assertNotEqual(r2["abs"], r["abs"])           # a data: URL works, no overwrite
        webp = b"RIFF\x10\x00\x00\x00WEBPVP8 " + b"\x00" * 16
        code, r3 = self.j("/api/upload", {"project": "alpha", "name": "x.png", "data": base64.b64encode(webp).decode()})
        self.assertEqual((code, r3["type"]), (200, "webp")); self.assertTrue(r3["path"].endswith(".webp"))  # type from the bytes

    def test_upload_refuses_bad_input(self):
        b64 = lambda raw: base64.b64encode(raw).decode()
        code, r = self.j("/api/upload", {"project": "alpha", "name": "a.png", "data": b64(b"<svg onload=alert(1)>")})
        self.assertEqual(code, 400); self.assertIn("png", r["error"])                   # svg/html/anything else: no
        self.assertEqual(self.j("/api/upload", {"project": "alpha", "name": "a.png", "data": "not base64!!"})[0], 400)
        self.assertEqual(self.j("/api/upload", {"project": "nope", "name": "a.png", "data": b64(self.PNG)})[0], 400)
        self.assertEqual(self.j("/api/upload", {"project": "alpha", "name": "a.png", "data": b64(self.PNG)}, raid=False)[0], 403)
        big = b64(self.PNG + b"\x00" * web.files.MAX_JSON_UPLOAD)
        code, r = self.j("/api/upload", {"project": "alpha", "name": "a.png", "data": big})
        self.assertEqual(code, 400); self.assertIn("25 MB", r["error"])
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=10)  # a huge body is refused unread
        c.putrequest("POST", "/raid/api/upload")
        for k, v in (("Cookie", "sid=admin"), ("X-Raid", "1"), ("Content-Type", "application/json"), ("Content-Length", str(50 << 20))):
            c.putheader(k, v)
        c.endheaders(); self.assertEqual(c.getresponse().status, 413); c.close()
        self.assertFalse((Path(self.dir) / ".raid" / "uploads").exists() and
                         [x for x in (Path(self.dir) / ".raid" / "uploads").iterdir() if x.name != ".gitignore"])

    def test_upload_never_follows_a_link_out_of_the_project(self):
        outside = self.tmp / "outside"; outside.mkdir()
        (Path(self.dir) / ".raid").mkdir(); (Path(self.dir) / ".raid" / "uploads").symlink_to(outside)
        code, r = self.j("/api/upload", {"project": "alpha", "name": "a.png", "data": base64.b64encode(self.PNG).decode()})
        self.assertEqual(code, 400); self.assertEqual(list(outside.iterdir()), [])

    # ------------------------------------------------------------ live terminal (WebSocket)
    def ws(self, path, cookie="sid=admin", origin="same"):
        s = socket.create_connection(("127.0.0.1", self.srv.server_port), timeout=10)
        key = base64.b64encode(os.urandom(16)).decode()
        host = f"127.0.0.1:{self.srv.server_port}"
        hdr = [f"GET /raid{path} HTTP/1.1", f"Host: {host}", "Upgrade: websocket", "Connection: Upgrade",
               f"Sec-WebSocket-Key: {key}", "Sec-WebSocket-Version: 13"]
        if cookie: hdr.append(f"Cookie: {cookie}")
        if origin: hdr.append(f"Origin: {'http://' + host if origin == 'same' else origin}")
        s.sendall(("\r\n".join(hdr) + "\r\n\r\n").encode())
        f = s.makefile("rb")
        status = f.readline().split()[1].decode()
        while f.readline() not in (b"\r\n", b""): pass
        self.addCleanup(s.close)
        return status, s, f, key

    @staticmethod
    def ws_send(s, obj):
        payload = json.dumps(obj).encode(); mask = os.urandom(4)
        n = len(payload)
        head = bytes([0x81]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + n.to_bytes(2, "big"))
        s.sendall(head + mask + bytes(c ^ mask[i % 4] for i, c in enumerate(payload)))

    @staticmethod
    def ws_read(f):
        h = f.read(2); n = h[1] & 0x7F
        if n == 126: n = int.from_bytes(f.read(2), "big")
        elif n == 127: n = int.from_bytes(f.read(8), "big")
        return h[0] & 0x0F, f.read(n)

    def shell_pane(self):
        """a plain bash window in the project's session (a fixed size, so a resize would show)"""
        r = subprocess.run(core.TMUX + ["new-window", "-t", core.tgt("alpha"), "-P", "-F", "#{pane_id}",
                                        "env PS1='$ ' bash --norc --noprofile"], capture_output=True, text=True, check=True)
        return r.stdout.strip()

    def read_until(self, f, pred, timeout=8):
        """read frames until pred(bytes_so_far, json_msgs) -> (bytes, msgs, binary frames)"""
        out = b""; msgs = []; frames = []; end = time.time() + timeout
        while time.time() < end and not pred(out, msgs):
            op, data = self.ws_read(f)
            if op == 2: out += data; frames.append(data)
            elif op == 1: msgs.append(json.loads(data))
            elif op == 8: break
        return out, msgs, frames

    def test_without_login_only_local_names_are_answered(self):
        import http.client
        from raidpoint import web
        srv = web.make_server(0, no_auth=True)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close); self.addCleanup(srv.shutdown)
        for host, want in (("127.0.0.1", 200), ("localhost", 200), ("evil.example", 403)):    # DNS rebinding
            c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=10)
            c.request("GET", "/api/state", headers={"Host": f"{host}:{srv.server_port}"})
            self.assertEqual(c.getresponse().status, want, host); c.close()

    def test_a_silent_connection_is_dropped_but_a_quiet_terminal_stays(self):
        self.assertEqual(self.srv.RequestHandlerClass.timeout, 60)
        self.srv.RequestHandlerClass.timeout = 1
        s = socket.create_connection(("127.0.0.1", self.srv.server_port), timeout=10); self.addCleanup(s.close)
        s.sendall(b"POST /api/phone/pair/claim HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n"
                  b"Content-Length: 100\r\n\r\n{")                             # no login, and the rest never comes
        while s.recv(4096): pass                                                       # answered and closed, not held
        pid = self.shell_pane()
        status, s, f, _ = self.ws(f"/api/term?project=alpha&pane={urllib.parse.quote(pid)}")
        self.assertEqual(status, "101")
        time.sleep(2.5)                                                                # nothing sent for longer than that
        self.ws_send(s, {"t": "ping"})
        _, msgs, _ = self.read_until(f, lambda o, m: {"t": "pong"} in m)
        self.assertIn({"t": "pong"}, msgs)

    def test_terminal_streams_bytes_and_types_into_the_pty(self):
        pid = self.shell_pane(); time.sleep(0.3)
        size = lambda: core.run_tmux("alpha", "display-message", "-p", "-t", pid, "#{window_width}x#{window_height}").stdout.strip()
        before = size()
        status, s, f, _ = self.ws(f"/api/term?project=alpha&pane={urllib.parse.quote(pid)}")
        self.assertEqual(status, "101")
        op, data = self.ws_read(f); hello = json.loads(data)
        self.assertEqual((op, hello["t"]), (1, "hello")); self.assertEqual(f"{hello['w']}x{hello['h']}", before)
        out, _, frames = self.read_until(f, lambda o, m: b"$" in o)                   # tmux paints the screen itself
        self.assertIn(b"$", out)
        for fr in frames: self.assertTrue(fr.startswith(web.SYNC_ON) and fr.endswith(web.SYNC_OFF))
        views = [x for x in core.tmux_local("list-sessions", "-F", "#{session_name}").stdout.split() if x.startswith(core.WEB_VIEW_PREFIX)]
        self.assertEqual(len(views), 1)                                                # a private grouped session...
        self.assertNotIn(views[0], [x["name"] for x in core.sessions_info()])           # ...hidden from the Sessions tab
        self.ws_send(s, {"t": "in", "d": "echo hel''lo-stream\r", "seq": 1, "cid": "tab-test-1"})
        out, msgs, _ = self.read_until(f, lambda o, m: b"hello-stream" in o and {"t": "ia", "seq": 1} in m)
        self.assertIn(b"hello-stream", out); self.assertIn({"t": "ia", "seq": 1}, msgs)  # output bytes + the ACK
        for _ in range(2):                                                             # re-sent after a reconnect: typed once
            self.ws_send(s, {"t": "in", "d": "echo once-$((40+2))\r", "seq": 2, "cid": "tab-test-1"})
        out, msgs, _ = self.read_until(f, lambda o, m: m.count({"t": "ia", "seq": 2}) == 2 and b"once-42" in o)
        self.assertEqual(msgs.count({"t": "ia", "seq": 2}), 2)
        self.ws_send(s, {"t": "ping"})
        _, msgs, _ = self.read_until(f, lambda o, m: {"t": "pong"} in m)
        self.assertIn({"t": "pong"}, msgs)
        time.sleep(0.3)
        screen = core.run_tmux("alpha", "capture-pane", "-p", "-t", pid).stdout
        self.assertEqual(screen.count("once-42"), 1, screen)
        self.assertEqual(size(), before)                                               # the browser never resized the agent
        f.close(); s.close()
        end = time.time() + 5                                                          # closing the tab cleans everything up
        while time.time() < end and any(x.startswith(core.WEB_VIEW_PREFIX) for x in core.alive()): time.sleep(0.1)
        self.assertFalse([x for x in core.alive() if x.startswith(core.WEB_VIEW_PREFIX)])
        self.assertEqual(core.tmux_local("list-clients").stdout.strip(), "")

    def test_on_a_server_a_click_opens_only_that_agent(self):
        with mock.patch.dict(os.environ, {"RAIDPOINT_HEADLESS": "0"}):                  # two agents in one shared window
            self.assertFalse(core.own_windows("alpha"))
            a = core.spawn_pane("alpha", "A", "cat", cwd=self.dir)[0]; b = core.spawn_pane("alpha", "B", "cat", cwd=self.dir)[0]
        info = lambda pid, what: core.run_tmux("alpha", "display-message", "-p", "-t", pid, what).stdout.strip()
        self.assertEqual(info(a, "#{window_id}"), info(b, "#{window_id}"))
        p = mock.patch.dict(os.environ, {"RAIDPOINT_HEADLESS": "1"}); p.start(); self.addCleanup(p.stop)
        c = core.spawn_pane("alpha", "C", "cat", cwd=self.dir)[0]                         # a new agent: its own window, big enough
        self.assertEqual(info(c, "#{window_panes} #{window_width}x#{window_height}"), "1 120x36")
        core.run_tmux("alpha", "select-pane", "-t", b)
        status, s, f, _ = self.ws(f"/api/term?project=alpha&pane={urllib.parse.quote(a)}"); self.assertEqual(status, "101")
        hello = json.loads(self.ws_read(f)[1]); self.assertEqual((hello["w"], hello["h"]), (120, 36))
        self.assertEqual(info(a, "#{window_panes}"), "1"); self.assertNotEqual(info(a, "#{window_id}"), info(b, "#{window_id}"))
        self.ws_send(s, {"t": "resize", "w": 90, "h": 30})
        _, msgs, _ = self.read_until(f, lambda o, m: {"t": "size", "w": 90, "h": 30} in m)
        self.assertIn({"t": "size", "w": 90, "h": 30}, msgs)
        self.ws_send(s, {"t": "resize", "w": "x"}); self.ws_send(s, {"t": "in", "d": "only-for-a\r", "seq": 1, "cid": "tab-test-9"})
        self.read_until(f, lambda o, m: {"t": "ia", "seq": 1} in m); time.sleep(0.4)
        text = lambda pid: core.run_tmux("alpha", "capture-pane", "-p", "-t", pid).stdout
        self.assertIn("only-for-a", text(a)); self.assertNotIn("only-for-a", text(b))
        f.close(); s.close(); end = time.time() + 5
        while time.time() < end and info(a, "#{window_width}") != "120": time.sleep(0.1)
        self.assertEqual(info(a, "#{window_width}x#{window_height} #{window-size}"), "120x36 latest")   # given back
        self.assertEqual({x["title"] for x in core.list_panes("alpha")} & {"A", "B", "C"}, {"A", "B", "C"})

    def test_overview_names_the_app_build(self):
        b = self.j("/api/overview")[1]["build"]
        self.assertRegex(b, r"^index-[\w-]{8}\.js$"); self.assertTrue((web.UI / b).exists())
        with mock.patch.object(web, "UI", self.tmp): self.assertEqual(web.web_build(), "")

    def test_terminal_says_gone_when_the_pane_closes(self):
        pid = self.shell_pane(); time.sleep(0.3)
        status, s, f, _ = self.ws(f"/api/term?project=alpha&pane={urllib.parse.quote(pid)}")
        self.assertEqual(status, "101"); self.ws_read(f)
        core.run_tmux("alpha", "kill-pane", "-t", pid)
        _, msgs, _ = self.read_until(f, lambda o, m: {"t": "gone"} in m)
        self.assertIn({"t": "gone"}, msgs)

    def test_stream_redactor_and_input_once(self):
        r = web.Redactor(["s3cr3t-value", "abc"])                                      # too short: never masked
        out = r.feed(b"x s3cr3t-value y abc") + r.feed(b" tail s3cr") + r.feed(b"3t-value!") + r.flush()
        self.assertEqual(out, b"x ************ y abc tail ************!")
        self.assertEqual(r.feed(b"no secret here"), b"no secret here")
        self.assertEqual(r.feed(b"ends with s3"), b"ends with "); self.assertEqual(r.flush(), b"s3")   # held, then let go
        self.assertEqual(web.Redactor([]).feed(b"abc"), b"abc")
        cid = f"t-{time.time()}"
        self.assertTrue(web.input_once(cid, 1)); self.assertFalse(web.input_once(cid, 1))
        self.assertTrue(web.input_once(cid, 2)); self.assertFalse(web.input_once(cid, 1))

    def test_terminal_websocket_guards(self):
        shell = core.list_panes("alpha")[0]["id"]; q = f"/api/term?project=alpha&pane={urllib.parse.quote(shell)}"
        self.assertEqual(self.ws(q, cookie="")[0], "401")                                # no login
        self.assertEqual(self.ws(q, cookie="sid=user")[0], "403")                        # not an admin
        self.assertEqual(self.ws(q, origin="https://evil.example")[0], "403")            # another site's page
        self.assertEqual(self.ws(q, origin="")[0], "403")                                # no Origin: not a browser tab of ours
        self.assertEqual(self.ws("/api/term?project=alpha&pane=%2599")[0], "400")         # unknown pane
        self.assertEqual(self.ws("/api/term?project=nope&pane=%250")[0], "400")
        self.assertEqual(self.ws(q)[0], "101")                                           # a plain terminal opens too

    def test_ws_frames(self):
        import io
        payload = b"x" * 300; mask = b"\x01\x02\x03\x04"
        masked = bytes(c ^ mask[i % 4] for i, c in enumerate(payload))
        self.assertEqual(web._ws_recv(io.BytesIO(bytes([0x81, 0x80 | 126]) + (300).to_bytes(2, "big") + mask + masked)), (1, payload))
        self.assertIsNone(web._ws_recv(io.BytesIO(bytes([0x81, 5]) + b"hello")))      # unmasked client frame: refused
        self.assertIsNone(web._ws_recv(io.BytesIO(bytes([0x81, 0x80 | 127]) + (1 << 30).to_bytes(8, "big"))))  # too big
        self.assertEqual(web._ws_frame(b"hi"), b"\x81\x02hi")
        self.assertEqual(web.ws_accept("dGhlIHNhbXBsZSBub25jZQ=="), "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")   # RFC 6455 example

import base64, socket, urllib.parse  # noqa: E402
from unittest import mock  # noqa: E402

if __name__ == "__main__":
    unittest.main()
