"""Phone API: pairing codes, device tokens (Bearer, only on /api/phone/*), the channels a phone reads and posts to."""
import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import contextlib, io, json, re, stat, sys, threading, time, unittest, urllib.error, urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401  (own temp home, before raidpoint)
from raidpoint import core, crew, phone, web   # noqa: E402


class PhoneApi(unittest.TestCase):
    def setUp(self):
        for f in core.DATA.glob("phone.*"): f.unlink()
        for f in core.TEAMDIR.glob("*.jsonl"): f.unlink()
        phone._HITS.clear()
        d = core.DATA / "alpha-dir"; d.mkdir(parents=True, exist_ok=True)
        core.update_projects(lambda db: db.__setitem__("alpha", {"dir": str(d), "alias": "al"}))
        p = mock.patch.object(web, "check_session", lambda cookie, cfg, cached=True: "ok" if cookie == "sid=admin" else "login")
        p.start(); self.addCleanup(p.stop)
        self.srv = web.make_server(0)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close); self.addCleanup(self.srv.shutdown)
        self.base = f"http://127.0.0.1:{self.srv.server_port}"

    def req(self, path, body=None, headers=None):
        h = {"Content-Type": "application/json"} if body is not None else {}
        h.update(headers or {})
        r = urllib.request.Request(self.base + path, data=None if body is None else json.dumps(body).encode(), headers=h)
        try:
            with urllib.request.urlopen(r, timeout=10) as res: return res.status, json.loads(res.read() or b"{}")
        except urllib.error.HTTPError as e:
            with e: return e.code, json.loads(e.read() or b"{}")

    def owner(self, path, body=None, raid=True):
        h = {"Cookie": "sid=admin"}
        if raid and body is not None: h["X-Raid"] = "1"
        return self.req(path, body, h)

    def claim(self, code, ip="10.0.0.1", device="Pixel 9"):
        return self.req("/api/phone/pair/claim", {"code": code, "device": device}, {"X-Forwarded-For": "9.9.9.9, " + ip})

    def paired(self):
        code, r = self.claim(phone.create_code("Launcher")["code"])
        self.assertEqual(code, 200)
        return {"Authorization": "Bearer " + r["token"]}

    def test_code_format_single_use_and_storage(self):
        self.assertEqual(self.req("/api/phone/pair", {})[0], 401)                    # not logged in
        self.assertEqual(self.owner("/api/phone/pair", {}, raid=False)[0], 403)      # cross-site form
        status, first = self.owner("/api/phone/pair", {"name": "Old"})
        self.assertEqual(status, 200)
        self.assertRegex(first["code"], r"^[A-HJ-NP-Z2-9]{4}-[A-HJ-NP-Z2-9]{4}$")
        self.assertAlmostEqual(first["expires"], time.time() + 600, delta=5)
        status, second = self.owner("/raid/api/phone/pair", {"name": "Launcher", "ttl_min": 1})
        self.assertEqual(status, 200)
        self.assertEqual(self.claim(first["code"])[0], 400)                          # a new code replaces the old one
        status, r = self.claim(second["code"].lower().replace("-", " "))
        self.assertEqual((status, r["name"], r["id"]), (200, "Launcher", 1))
        self.assertRegex(r["token"], r"^[A-Za-z0-9_-]{43}$")
        self.assertEqual(self.claim(second["code"])[0], 400)                         # single use
        f = core.DATA / "phone.json"
        self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o600)
        self.assertNotIn(r["token"], f.read_text())
        self.assertNotIn(second["code"].replace("-", ""), f.read_text())
        for bad in (0, 61, "5", True):
            self.assertEqual(self.owner("/api/phone/pair", {"ttl_min": bad})[0], 400, bad)

    def test_expiry_and_burn(self):
        code = phone.create_code(ttl_min=1)["code"]
        with mock.patch.object(phone.time, "time", return_value=time.time() + 61):
            self.assertEqual(self.claim(code)[0], 400)
        code = phone.create_code()["code"]
        for i in range(5):                                                           # wrong tries add up across addresses
            self.assertEqual(self.claim("AAAA-AAAA" if code != "AAAA-AAAA" else "BBBB-BBBB", ip=f"10.1.0.{i}")[0], 400)
        self.assertEqual(self.claim(code, ip="10.1.0.9")[0], 400)                    # burned
        code = phone.create_code()["code"]
        for i in range(4): self.claim("", ip=f"10.2.0.{i}")
        self.assertEqual(self.claim(code, ip="10.2.0.9")[0], 200)                    # four are not enough

    def test_rate_limit(self):
        for _ in range(5): self.assertEqual(self.claim("nope", ip="10.3.0.1")[0], 400)
        self.assertEqual(self.claim("nope", ip="10.3.0.1"), (429, {"error": "too many attempts"}))
        self.assertEqual(self.claim("nope", ip="10.3.0.2")[0], 400)                  # per address
        with mock.patch.object(phone.time, "time", return_value=time.time() + 61):
            self.assertEqual(self.claim("nope", ip="10.3.0.1")[0], 400)
        self.assertEqual(self.req("/api/phone/pair/claim", {}, {"Content-Type": "text/plain"})[0], 415)

    def test_bearer_only_on_phone_routes(self):
        auth = self.paired()
        self.assertEqual(self.req("/api/phone/projects", headers=auth)[0], 200)
        self.assertEqual(self.req("/raid/api/phone/projects", headers=auth)[0], 200)
        for path in ("/api/state", "/api/profiles", "/api/feed?channel=alpha", "/api/phone/devices", "/api/phone/other"):
            self.assertEqual(self.req(path, headers=auth)[0], 401, path)
        for path in ("/api/chat", "/api/phone/pair", "/api/phone/devices/revoke"):
            self.assertEqual(self.req(path, {"id": 1}, {**auth, "X-Raid": "1"})[0], 401, path)
        self.assertEqual(len(phone.devices()), 1)
        for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": "Basic x"}, {"Cookie": "sid=admin"}):
            self.assertEqual(self.req("/api/phone/projects", headers=headers), (401, {"error": "unpaired"}))
            self.assertEqual(self.req("/api/phone/team", {"project": "alpha", "text": "x"}, headers)[0], 401)

    def test_revoke(self):
        auth = self.paired()
        status, r = self.owner("/api/phone/devices")
        self.assertEqual(status, 200)
        dev = r["devices"][0]
        self.assertEqual(set(dev), {"id", "name", "device", "created", "last_used", "via_luna"})
        self.assertEqual((dev["name"], dev["device"], dev["last_used"]), ("Launcher", "Pixel 9", 0))
        self.req("/api/phone/projects", headers=auth)
        used = phone.devices()[0]["last_used"]
        self.assertGreater(used, 0)
        self.req("/api/phone/projects", headers=auth)
        self.assertEqual(phone.devices()[0]["last_used"], used)                      # throttled
        self.assertEqual(self.owner("/api/phone/devices/revoke", {"id": dev["id"]}, raid=False)[0], 403)
        self.assertEqual(self.owner("/api/phone/devices/revoke", {"id": 99})[0], 404)
        self.assertEqual(self.owner("/api/phone/devices/revoke", {"id": dev["id"]})[0], 200)
        self.assertEqual(self.req("/api/phone/projects", headers=auth), (401, {"error": "unpaired"}))

    def test_projects_and_team_read(self):
        auth = self.paired()
        core.team_post("alpha", "Lead", "human", "first\nsecond line")
        m = core.team_post("alpha", "w-x", "all", "newer")
        status, r = self.req("/api/phone/projects", headers=auth)
        self.assertEqual(status, 200)
        rows = {c["id"]: c for c in r["channels"]}
        self.assertTrue({"general", "deploy", "alpha"} <= set(rows))
        a = rows["alpha"]
        self.assertEqual((a["name"], a["alias"], a["leader"]["name"], a["last_text"], a["last_ts"]),
                         ("alpha", "al", "@al", "newer", m["ts"]))
        self.assertTrue(a["leader"]["avatar"] and a["leader"]["color"])
        self.assertEqual(set(a["leader"]), {"name", "avatar", "color", "icon", "featured"})
        self.assertEqual(rows["general"]["leader"]["name"], "luna")
        status, r = self.req("/api/phone/team?project=alpha", headers=auth)
        self.assertEqual([x["text"] for x in r["messages"]], ["first\nsecond line", "newer"])
        x = r["messages"][0]
        self.assertEqual(set(x), {"id", "ts", "from", "to", "text", "kind", "avatar", "icon", "featured", "attachments", "reply_to"})
        self.assertEqual((x["from"], x["to"], x["kind"]), ("@al", "you", "msg"))
        status, later = self.req(f"/api/phone/team?project=alpha&since={x['ts']!r}", headers=auth)
        self.assertEqual([y["text"] for y in later["messages"]], ["newer"])
        status, one = self.req("/api/phone/team?project=alpha&limit=1", headers=auth)
        self.assertEqual([y["text"] for y in one["messages"]], ["newer"])
        self.assertEqual(self.req("/api/phone/team?project=general", headers=auth)[0], 200)
        for bad in ("project=nope", "project=_general", "project=../x", "", "project=alpha&since=x", "project=alpha&since=nan"):
            self.assertEqual(self.req("/api/phone/team?" + bad, headers=auth)[0], 400, bad)

    def test_agent_secret_request_on_the_phone(self):
        auth = self.paired()
        core.REQDIR.mkdir(parents=True, exist_ok=True)
        for f in core.REQDIR.glob("*.json"): f.unlink()
        f = core.REQDIR / "abcd123456.json"
        f.write_text(json.dumps({"id": "abcd123456", "kind": "secret", "project": "alpha", "status": "pending", "ts": time.time() - 300,
                                 "timeout": 600, "who": "Lead", "detail": "Command: x\nSecrets: ERP\nPurpose: list bases"}))
        status, r = self.req("/api/phone/approvals", headers=auth)
        self.assertEqual(status, 200)
        (a,) = [x for x in r["approvals"] if x["id"] == "abcd123456"]      # older than 2 min: still there (10 min wait)
        self.assertEqual((a["target"], a["by"], a["why"], a["kind"]), ("secrets", "Lead", "list bases", "secret"))
        self.assertEqual(self.req("/api/phone/approvals/decide", {"id": "abcd123456", "approve": True}, auth), (200, {"ok": True, "status": "approved"}))
        self.assertEqual(json.loads(f.read_text())["status"], "approved")
        f.unlink()

    def test_team_post(self):
        auth = self.paired()                                                         # no cookie, no X-Raid
        with mock.patch.object(crew, "chat", return_value="to @al: queued") as chat:
            self.assertEqual(self.req("/api/phone/team", {"project": "alpha", "text": " hi " + "x" * 5000}, auth),
                             (200, {"ok": True, "result": "to @al: queued"}))
            channel, text, who = chat.call_args[0]
            self.assertEqual((channel, who, len(text), text[:3]), ("alpha", core.HUMAN, 5003, "hi "))   # long text arrives whole
            self.req("/api/phone/team", {"project": "alpha", "text": "y" * (web.MAX_MSG + 10)}, auth)
            text = chat.call_args[0][1]
            self.assertEqual(len(text), web.MAX_MSG); self.assertIn("cut: the message had", text)       # too long: cut, and it says so
            self.req("/api/phone/team", {"project": "general", "text": "yo"}, auth)
            self.assertEqual(chat.call_args[0][0], crew.GENERAL)
            chat.reset_mock()
            for bad in ({"project": "nope", "text": "x"}, {"project": "alpha", "text": "  "}, {"project": "_general", "text": "x"}):
                self.assertEqual(self.req("/api/phone/team", bad, auth)[0], 400, bad)
            for cmd in ("/allow 3", " /super root x", "@root reboot", "hey @HOME do it"):   # owner powers stay on the web
                self.assertEqual(self.req("/api/phone/team", {"project": "alpha", "text": cmd}, auth)[0], 403, cmd)
            chat.assert_not_called()
            self.req("/api/phone/team", {"project": "alpha", "text": "mail@root.com and 1/2"}, auth)
            chat.assert_called_once()
        status, _ = self.req("/api/phone/team", {"project": "deploy", "text": "seen"}, auth)   # the real crew.chat
        self.assertEqual(status, 200)
        self.assertEqual(core.team_read(crew.DEPLOY)[-1]["from"], core.HUMAN)

    def test_team_post_reply_to(self):
        auth = self.paired()
        q = core.team_post("alpha", "Lead", "human", "ready @other?")
        with mock.patch.object(crew, "enable"), mock.patch.object(crew, "deliver", return_value="queued"):
            self.assertEqual(self.req("/api/phone/team", {"project": "alpha", "text": "yes", "reply_to": q["id"]}, auth)[0], 200)
            self.assertEqual(self.req("/api/phone/team", {"project": "alpha", "text": "no", "reply_to": "bad"}, auth)[0], 200)
        _, r = self.req("/api/phone/team?project=alpha", headers=auth)
        by = {x["text"]: x for x in r["messages"]}
        self.assertEqual(by["yes"]["reply_to"], {"id": q["id"], "from": "Lead", "excerpt": "ready other?"})
        self.assertIsNone(by["no"]["reply_to"])

    def test_cli(self):
        def run(*argv, human=True):
            out = io.StringIO()
            with mock.patch.object(crew, "is_human", return_value=human), contextlib.redirect_stdout(out):
                return phone.main(list(argv)), out.getvalue()
        self.assertEqual(run("pair", human=False)[0], 1)                             # an agent can't pair itself
        status, out = run("pair", "--name", "Desk")
        self.assertEqual(status, 0)
        self.assertEqual(self.claim(re.search(r"[A-Z2-9]{4}-[A-Z2-9]{4}", out).group(0))[1]["name"], "Desk")
        self.assertIn("Desk  (Pixel 9)", run("list")[1])
        self.assertEqual(run("revoke", "1", human=False)[0], 1)
        self.assertEqual(run("revoke", "1")[0], 0)
        self.assertEqual(run("revoke", "1")[0], 1)
        self.assertIn("no paired phone", run("list")[1])
        self.assertEqual(run("pair", "--bogus", "x")[0], 2)

    def test_luna_mint_and_revoke(self):
        from raidpoint import hub
        def call(name, args):
            r = hub.handle(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}))
            return json.loads(r["result"]["content"][0]["text"])
        self.assertTrue({"phone_mint", "phone_revoke"} <= hub.HUB_TOOLS)
        with self.assertRaises(ValueError): phone.t_phone_mint({"luna_device_id": "7"})          # a leader / the human: no
        m = call("phone_mint", {"luna_device_id": 7, "device": "Pixel 9"})
        self.assertEqual((m["base"], m["name"]), ("https://raid.satela.com.br", "Launcher (via Luna)"))
        auth = {"Authorization": "Bearer " + m["token"]}
        self.assertEqual(self.req("/api/phone/projects", headers=auth)[0], 200)
        self.assertTrue(phone.devices()[0]["via_luna"])
        again = call("phone_mint", {"luna_device_id": "7"})                                      # replaces, never piles up
        self.assertEqual(self.req("/api/phone/projects", headers=auth)[0], 401)
        self.assertEqual(len(phone.devices()), 1)
        other = phone.create_code("Mine"); self.claim(other["code"])                              # a code-paired phone stays
        self.assertEqual(call("phone_revoke", {"luna_device_id": 7}), {"ok": True, "revoked": 1})
        self.assertEqual(self.req("/api/phone/projects", headers={"Authorization": "Bearer " + again["token"]})[0], 401)
        self.assertEqual([d["name"] for d in phone.devices()], ["Mine"])
        self.assertEqual(call("phone_revoke", {"luna_device_id": "7"}), {"ok": False, "revoked": 0})
        self.assertIn("error", json.dumps(hub.handle(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                                                  "params": {"name": "phone_mint", "arguments": {}}}))))


if __name__ == "__main__":
    unittest.main()


class PhoneCommands(__import__("unittest").TestCase):
    def test_safe_list_only(self):
        from raidpoint import phone
        for ok in ("/night on", "/night off", "/help", "/wake @scm", "/sleep @scm", "/task fix the login", "hello"):
            self.assertTrue(phone.plain_message(ok), ok)
        for bad in ("/allow @scm", "/super root x", "/redeploy @scm", "/worker x", "/image a fox", "/", "@root reboot",
                    "/task @home wipe", "/wake @root"):
            self.assertFalse(phone.plain_message(bad), bad)
