"""Connector tools with mocked Google HTTP, IMAP and approval: nothing leaves without a yes, no secret comes back."""
import base64, email, hashlib, hmac, io, json, os, ssl, sys, tempfile, threading, time, unittest, urllib.error, urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401  (own temp home, before raidpoint)
from raidpoint import core, connectors, connector_tools as ct, hub, tools, web   # noqa: E402

TOKEN = "ya29.super-secret-token"
PASSWORD = "bridge-secret-password"


def b64(s):
    return base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")


def call(name, args=None):
    r = tools.mcp_dispatch({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args or {}}})
    return json.loads(r["result"]["content"][0]["text"])


def patch(case, obj, name, value):
    p = mock.patch.object(obj, name, value); p.start(); case.addCleanup(p.stop)


class Base(unittest.TestCase):
    def setUp(self):
        self.asked, self.answer = [], True
        patch(self, core, "ask_approval", lambda kind, project, detail, timeout=120, **kw: self.asked.append(detail) or self.answer)
        patch(self, core, "whoami", lambda project=None: core.CALLER.get() or "Lead")
        patch(self, connectors, "config", lambda name: {"proton-mail": {"account": "k@proton.me"},
              "whatsapp": {"channel": "chan"}, "google": {"quota_project": "proj-1"}}.get(name, {}))


class Google(Base):
    def setUp(self):
        super().setUp()
        self.requests, self.answers = [], []
        self.logins = []
        patch(self, connectors.Google, "token", lambda s: self.logins.append(1) or TOKEN)
        patch(self, ct, "_TOKEN", {"key": None, "at": 0.0, "v": ""})
        pool = ct.ThreadPoolExecutor
        patch(self, ct, "ThreadPoolExecutor", lambda max_workers: pool(max_workers=1))      # the answers come in order
        case = self

        class Opener:
            def open(self, req, timeout=None):
                case.requests.append(req)
                a = case.answers.pop(0)
                if isinstance(a, int):
                    raise urllib.error.HTTPError(req.full_url, a, "no", {}, io.BytesIO(
                        json.dumps({"error": {"message": f"bad {TOKEN}"}}).encode()))
                return io.BytesIO(json.dumps(a).encode())
        patch(self, ct.urllib.request, "build_opener", lambda *a: Opener())

    def test_calendar_list(self):
        self.answers = [{"items": [{"id": "1", "summary": "Call", "start": {"dateTime": "2026-01-02T10:00:00-03:00"},
                                    "end": {"date": "2026-01-03"}, "attendees": [{"email": "a@b.com"}]}]}]
        r = call("calendar_list")
        self.assertEqual((r["events"][0]["summary"], r["events"][0]["attendees"]), ("Call", ["a@b.com"]))
        req = self.requests[0]
        self.assertIn("/calendars/primary/events?timeMin=", req.full_url)
        self.assertEqual(req.get_header("Authorization"), f"Bearer {TOKEN}")
        self.assertEqual(req.get_header("X-goog-user-project"), "proj-1")
        self.assertEqual(self.asked, [])

    def test_calendar_create_approved_and_denied(self):
        args = {"summary": "Demo\nfake line", "start": "2026-01-02T10:00:00-03:00", "end": "2026-01-02T11:00:00-03:00",
                "attendees": ["a@b.com"]}
        self.answer = False
        self.assertIn("denied", call("calendar_create", args)["error"])
        self.assertEqual(self.requests, [])
        self.assertNotIn("\n", self.asked[0])
        for part in ("Demo fake line", "2026-01-02T10:00:00-03:00", "a@b.com"):
            self.assertIn(part, self.asked[0])
        self.answer, self.answers = True, [{"id": "ev1", "htmlLink": "https://x"}]
        self.assertEqual(call("calendar_create", args)["created"], "ev1")
        self.assertIn("sendUpdates=all", self.requests[0].full_url)
        self.assertEqual(json.loads(self.requests[0].data)["attendees"], [{"email": "a@b.com"}])

    def test_calendar_create_bad_input_never_asks(self):
        for start, end in (("2026-01-02T10:00:00", "2026-01-02T11:00:00"), ("2026-01-02", "2026-01-02T11:00:00Z")):
            self.assertIn("error", call("calendar_create", {"summary": "x", "start": start, "end": end}))
        self.assertEqual((self.asked, self.requests), ([], []))

    def test_gmail_search_and_read(self):
        head = {"headers": [{"name": "From", "value": "a@b.com"}, {"name": "Subject", "value": "Hi"},
                            {"name": "List-Unsubscribe", "value": "<mailto:u@b.com>"}]}
        self.answers = [{"messages": [{"id": "m1", "threadId": "t9"}]}, {"payload": head, "snippet": "it&#39;s", "threadId": "t9"}]
        r = call("gmail_search", {"query": "from:a", "max": 99})
        self.assertEqual((r["messages"][0]["subject"], r["messages"][0]["snippet"]), ("Hi", "it's"))
        self.assertEqual((r["messages"][0]["thread_id"], r["messages"][0]["list_unsubscribe"]), ("t9", "<mailto:u@b.com>"))
        self.assertIn("metadataHeaders=List-Unsubscribe", self.requests[1].full_url)
        self.assertIn("maxResults=25", self.requests[0].full_url)
        parts = [{"mimeType": "text/html", "body": {"data": b64("<p>html</p>")}},
                 {"mimeType": "text/plain", "body": {"data": b64("olá " + "x" * 9000)}}]
        self.answers = [{"id": "m1", "payload": {**head, "parts": parts}}]
        body = call("gmail_read", {"id": "m1"})["body"]
        self.assertTrue(body.startswith("olá ")); self.assertIn("[truncated", body); self.assertLess(len(body), 8100)

    def test_gmail_draft_only_drafts(self):
        orig = {"threadId": "t1", "payload": {"headers": [{"name": "Message-Id", "value": "<a@x>"}]}}
        self.answers = [orig, {"id": "d1"}]
        r = call("gmail_draft", {"to": "a@b.com", "subject": "Re: Hi", "body": "olá", "reply_to_id": "m1"})
        self.assertIn("NOT sent", r["note"])
        self.assertTrue(self.requests[1].full_url.endswith("/drafts"))
        sent = json.loads(self.requests[1].data)["message"]
        msg = email.message_from_bytes(base64.urlsafe_b64decode(sent["raw"]))
        self.assertEqual((sent["threadId"], msg["In-Reply-To"], msg["To"]), ("t1", "<a@x>", "a@b.com"))
        self.assertEqual(self.asked, [])
        self.assertFalse([q for q in self.requests if "/send" in q.full_url])

    def test_header_injection_refused(self):
        self.assertIn("error", call("gmail_draft", {"to": "a@b.com", "subject": "x\r\nBcc: z@z.com", "body": "b"}))
        self.assertEqual(self.requests, [])

    def test_errors_say_how_to_log_in_and_hide_the_token(self):
        self.answers = [401, 401]                                    # refused, a new token, refused again: only then an error
        e = call("calendar_list")["error"]; self.assertEqual((len(self.requests), len(self.logins)), (2, 2))
        self.assertIn("devraid connect login google", e); self.assertNotIn(TOKEN, e)

    def test_one_login_serves_many_requests(self):
        self.answers = [{"messages": [{"id": "1"}, {"id": "2"}]}, {"snippet": "a"}, {"snippet": "b"}, 401, {"items": []}]
        self.assertEqual([m["snippet"] for m in call("gmail_search", {"query": "x"})["messages"]], ["a", "b"])
        self.assertEqual(len(self.logins), 1)
        self.assertEqual(call("calendar_list")["events"], []); self.assertEqual(len(self.logins), 2)       # refused: asked again
        with mock.patch.object(ct, "_adc_key", lambda: "another login"): ct._google_token()
        self.assertEqual(len(self.logins), 3)
        ct._TOKEN["at"] -= ct.TOKEN_S + 1; ct._TOKEN["key"] = ct._adc_key(); ct._google_token(); self.assertEqual(len(self.logins), 4)


class FakeImap:
    error = ct.imaplib.IMAP4.error
    log = []
    raw = (b"From: a@b.com\r\nSubject: =?utf-8?q?Ol=C3=A1?=\r\nMessage-ID: <q@x>\r\nReferences: <root@x> <p@x>\r\n"
           b"List-Unsubscribe: <https://u.example/x>\r\nContent-Type: text/plain\r\n\r\nbody line\r\n")
    fail_login = False

    def __init__(self, host, port, timeout=None): self.log.append(("connect", host, port))
    def starttls(self, ctx): self.log.append(("starttls", ctx.verify_mode, ctx.check_hostname))
    def login(self, user, password):
        if self.fail_login: raise self.error(f"bad {password}")
        self.log.append(("login", user, password))
    def select(self, box, readonly=False): self.log.append(("select", box, readonly)); return "OK", [b"1"]
    def uid(self, cmd, *a):
        self.log.append((cmd, *a, getattr(self, "literal", None)))
        if cmd == "SEARCH": return "OK", [b"3 7"]
        return "OK", [(b"1 (BODY[] {1}", self.raw), b")"]
    def append(self, box, flags, date, data): self.log.append(("append", box, flags, data)); return "OK", [b""]
    def logout(self): self.log.append(("logout",))


class Mail(Base):
    def setUp(self):
        super().setUp()
        FakeImap.log, FakeImap.fail_login = [], False
        patch(self, ct.imaplib, "IMAP4", FakeImap)
        patch(self, connectors.ProtonMail, "token", lambda s: PASSWORD)

    def test_search_and_read(self):
        r = call("mail_search", {"query": "olá"})
        self.assertEqual([m["id"] for m in r["messages"]], ["7", "3"])
        self.assertEqual((r["messages"][0]["subject"], r["messages"][0]["snippet"]), ("Olá", "body line"))
        self.assertIn(("starttls", ssl.CERT_NONE, False), FakeImap.log)
        self.assertIn(("select", "INBOX", True), FakeImap.log)
        self.assertIn(("SEARCH", "CHARSET", "UTF-8", "TEXT", "olá".encode()), FakeImap.log)
        self.assertEqual(call("mail_read", {"id": "7"})["body"], "body line\n")
        self.assertNotIn(PASSWORD, json.dumps(r))
        self.assertIn("error", call("mail_read", {"id": "1:*"}))
        self.assertEqual((r["messages"][0]["thread_id"], r["messages"][0]["message_id"], r["messages"][0]["list_unsubscribe"]),
                         ("<root@x>", "<q@x>", "<https://u.example/x>"))

    def test_sent_folder(self):                                  # replies sent from Proton count as answered
        FakeImap.log = []
        call("mail_search", {"folder": "sent"}); call("mail_read", {"id": "7", "folder": "Sent"})
        self.assertEqual([x for x in FakeImap.log if x[0] == "select"], [("select", "Sent", True)] * 2)
        self.assertIn("error", call("mail_search", {"folder": "trash"}))

    def test_draft_is_appended_never_sent(self):
        r = call("mail_draft", {"to": "a@b.com", "subject": "Oi", "body": "texto", "reply_to_id": "7"})
        self.assertIn("NOT sent", r["note"])
        _, box, flags, data = next(x for x in FakeImap.log if x[0] == "append")
        msg = email.message_from_bytes(data)
        self.assertEqual((box, flags, msg["From"], msg["In-Reply-To"]), ("Drafts", r"(\Draft)", "k@proton.me", "<q@x>"))
        self.assertEqual(self.asked, [])

    def test_self_signed_only_on_localhost(self):
        self.assertEqual(ct._imap_context("mail.example.com").verify_mode, ssl.CERT_REQUIRED)

    def test_login_failure_hides_the_password(self):
        FakeImap.fail_login = True
        e = call("mail_search")["error"]
        self.assertIn("devraid connect login proton-mail", e); self.assertNotIn(PASSWORD, e)
        self.assertIn(("logout",), FakeImap.log)


class WhatsAppAndAccess(Base):
    def setUp(self):
        super().setUp()
        self.sent = []
        patch(self, connectors.WhatsApp, "token", lambda s: "hub-secret")
        patch(self, connectors.WhatsApp, "send", lambda s, to, text, channel=None: self.sent.append((to, text, channel)) or "id1")

    def test_send_approved_and_denied(self):
        args = {"to": "5511999999999@s.whatsapp.net", "text": "oi\ntudo bem?"}
        self.answer = False
        self.assertIn("denied", call("whatsapp_send", args)["error"])
        self.assertEqual(self.sent, [])
        self.assertIn("5511999999999@s.whatsapp.net", self.asked[0]); self.assertIn("oi tudo bem?", self.asked[0])
        self.answer = True
        self.assertEqual(call("whatsapp_send", args), {"sent": True, "id": "id1"})
        self.assertEqual(self.sent, [(args["to"], args["text"], "chan")])
        self.assertIn("error", call("whatsapp_send", {**args, "text": "x" * 1001}))
        self.assertEqual(len(self.asked), 2)

    def test_workers_are_refused_and_luna_is_not(self):
        with mock.patch.object(core, "whoami", lambda project=None: "w-x"):
            self.assertIn("not workers", call("whatsapp_send", {"to": "55119999", "text": "x"})["error"])
        self.assertEqual((self.asked, self.sent), ([], []))
        names = set(ct.catalog())
        self.assertEqual(len(names), 12)
        self.assertLessEqual(names, hub.HUB_TOOLS)
        r = hub.handle(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params":
                                   {"name": "whatsapp_send", "arguments": {"to": "55119999", "text": "x"}}}))
        self.assertFalse(r["result"]["isError"])
        self.assertTrue(self.asked[0].startswith("luna: "))

    def test_connectors_status(self):
        fake = [{"name": "github", "description": "d", "cli": "gh", "ok": True, "detail": "logged in", "account": "kleber-code"}]
        with mock.patch.object(connectors, "overview", lambda: fake):
            with mock.patch.object(core, "whoami", lambda project=None: "w-x"):          # read-only: workers may look too
                r = call("connectors_status", {})
        self.assertEqual(r["connectors"][0]["login"], "devraid connect login github")
        self.assertTrue(r["connectors"][0]["ok"])

    def test_inbound_webhook(self):
        srv = web.make_server(port=0, no_auth=True)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close); self.addCleanup(srv.shutdown)

        def post(body, ts=None, secret="hub-secret", headers=None):
            ts = str(int(ts or time.time()))
            sig = "sha256=" + hmac.new(secret.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()
            req = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}/webhook/whatsapp", data=body,
                                         headers={"x-ukari-momento": ts, "x-ukari-assinatura": sig, **(headers or {})})
            try:
                with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=5) as r:
                    return r.status
            except urllib.error.HTTPError as e:
                return e.code

        body = json.dumps({"de": "5511988887777", "texto": "olá"}).encode()
        self.assertEqual(post(body, secret="wrong"), 401)
        self.assertEqual(post(body, ts=time.time() - 400), 401)
        self.assertEqual(post(body, headers={"X-Forwarded-For": "1.2.3.4"}), 404)
        self.assertEqual(post(body, headers={"Host": "dashboard.satela.com.br"}), 404)
        self.assertEqual(core.team_read("dev-raid"), [])
        now = time.time()
        self.assertEqual((post(body, ts=now), post(body, ts=now)), (200, 200))
        msgs = core.team_read("dev-raid")
        self.assertEqual(len(msgs), 1)
        self.assertEqual((msgs[0]["from"], msgs[0]["to"]), ("whatsapp", "luna"))
        self.assertIn("5511988887777", msgs[0]["text"]); self.assertIn("olá", msgs[0]["text"])


if __name__ == "__main__":
    unittest.main()


class HubApprovals(unittest.TestCase):
    """Kleber's rule: one approval; Luna answers the pending connector request, never other kinds"""
    def setUp(self):
        import tempfile, pathlib
        self._old = core.REQDIR
        core.REQDIR = pathlib.Path(tempfile.mkdtemp())
        p = mock.patch.object(core, "whoami", lambda project=None: "luna"); p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        core.REQDIR = self._old

    def _req(self, rid, kind, **extra):
        import json, time
        (core.REQDIR / f"{rid}.json").write_text(json.dumps({"id": rid, "kind": kind, "status": "pending", "ts": time.time(),
                                                             "timeout": 120, "detail": "d", "project": "p", **extra}))

    def test_list_and_decide_only_connector(self):
        import json
        self._req("aaaa111111", "connector", tool="whatsapp_send", args={"to": "x", "text": "hi"}, who="luna")
        self._req("bbbb222222", "secret")
        got = ct.t_approvals_pending({})["approvals"]
        self.assertEqual([g["id"] for g in got], ["aaaa111111"])
        self.assertEqual(got[0]["tool"], "whatsapp_send")
        self.assertGreater(got[0]["expires_in"], 100)
        self.assertIn("error", ct.t_approval_decide({"id": "bbbb222222", "approve": True}))
        self.assertIn("error", ct.t_approval_decide({"id": "aaaa111111", "approve": "yes"}))
        r = ct.t_approval_decide({"id": "aaaa111111", "approve": True})
        self.assertEqual(r["status"], "approved")
        self.assertEqual(json.loads((core.REQDIR / "aaaa111111.json").read_text())["status"], "approved")
        self.assertEqual(json.loads((core.REQDIR / "bbbb222222.json").read_text())["status"], "pending")
        self.assertIn("error", ct.t_approval_decide({"id": "aaaa111111", "approve": False}))

    def test_leaders_cannot_approve(self):
        self._req("cccc333333", "connector", tool="whatsapp_send")
        with mock.patch.object(core, "whoami", lambda project=None: "satela-lead"):
            self.assertIn("error", ct.t_approval_decide({"id": "cccc333333", "approve": True}))
        self.assertEqual(ct.t_approval_decide({"id": "cccc333333", "approve": False})["status"], "denied")

    def test_hub_allows_them(self):
        from raidpoint import hub
        self.assertTrue({"approvals_pending", "approval_decide"} <= hub.HUB_TOOLS)
