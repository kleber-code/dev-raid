"""Connectors with mocked CLIs, sockets and hub: missing CLI, logged out, logged in; never a secret in the output."""
import contextlib, hashlib, hmac, io, json, os, subprocess, sys, tempfile, threading, tomllib, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401  (own temp home, before raidpoint)
from raidpoint import core, connectors   # noqa: E402

TOKEN = "ya29.super-secret-token"


def cli(answers):
    """fake subprocess.run: {argv prefix: (code, stdout, stderr)}"""
    def fake(argv, **kw):
        assert kw.get("stdin") == subprocess.DEVNULL and kw.get("timeout")
        for prefix, (code, out, err) in answers.items():
            if " ".join(argv).startswith(prefix): return subprocess.CompletedProcess(argv, code, out, err)
        raise AssertionError(f"unexpected command {argv}")
    return mock.patch.object(connectors.subprocess, "run", fake)

def which(found=True):
    return mock.patch.object(connectors.shutil, "which", lambda n: f"/usr/bin/{n}" if found else None)

def settings(**sections):
    return mock.patch.object(connectors, "config", lambda name: sections.get(name.replace("-", "_"), {}))

def status(name):
    return connectors.get(name).status()


class Cli(unittest.TestCase):
    def test_missing_cli(self):
        with which(False):
            for name in ("google", "github", "proton-mail", "proton-pass"):
                r = status(name)
                self.assertFalse(r["ok"]); self.assertIn("not installed", r["detail"]); self.assertIsNone(r["account"])

    def test_google_logged_out_and_in(self):
        has = mock.patch.object(connectors.Google, "has_adc", lambda self: True)
        has.start(); self.addCleanup(has.stop)
        with which(), cli({"gcloud auth list": (0, "[]", ""), "gcloud auth application-default": (1, "", "no ADC")}):
            r = status("google")
            self.assertFalse(r["ok"]); self.assertIn("not logged in", r["detail"])
            with self.assertRaises(connectors.ConnectorError): connectors.get("google").token()
        accounts = json.dumps([{"account": "k@example.com", "status": "ACTIVE"}])
        with which(), cli({"gcloud auth list": (0, accounts, ""), "gcloud auth application-default": (0, TOKEN + "\n", "")}):
            r = status("google")
            self.assertEqual((r["ok"], r["account"]), (True, "k@example.com"))
            self.assertNotIn(TOKEN, json.dumps(r))
            self.assertEqual(connectors.get("google").token(), TOKEN)

    def test_google_steps(self):
        with settings(google={"client_id_file": "/x/client.json", "quota_project": "proj-1"}):
            steps = "\n".join(connectors.get("google").login_steps())
        self.assertIn("--no-browser --client-id-file=/x/client.json --scopes=openid,", steps)
        self.assertIn("gmail.modify", steps); self.assertIn("set-quota-project proj-1", steps)

    def test_google_without_credentials_never_asks_for_a_token(self):
        with which(), mock.patch.object(connectors.Google, "has_adc", lambda self: False), cli({"gcloud auth list": (0, "[]", "")}):
            self.assertIn("not logged in", status("google")["detail"])

    def test_github(self):
        with which(), cli({"gh auth status": (1, "", "You are not logged into any GitHub hosts.")}):
            self.assertFalse(status("github")["ok"])
        with which(), cli({"gh auth status": (0, "  ✓ Logged in to github.com account octocat (hosts.yml)\n", "")}):
            self.assertEqual(status("github"), {"ok": True, "detail": "logged in", "account": "octocat"})

    def test_proton_pass(self):
        with which(), cli({"pass-cli info": (1, "", "not logged in")}):
            self.assertFalse(status("proton-pass")["ok"])
        with which(), cli({"pass-cli info": (0, "Email: k@proton.me\n", "")}):
            self.assertEqual(status("proton-pass")["account"], "k@proton.me")

    def test_timeout(self):
        def slow(argv, **kw): raise subprocess.TimeoutExpired(argv, kw["timeout"])
        with which(), mock.patch.object(connectors.subprocess, "run", slow):
            self.assertIn("timed out", status("github")["detail"])


class ProtonMail(unittest.TestCase):
    def test_down_then_up(self):
        defaults = settings(); defaults.start(); self.addCleanup(defaults.stop)
        with which(), mock.patch.object(connectors.socket, "create_connection", side_effect=ConnectionRefusedError):
            r = status("proton-mail")
            self.assertFalse(r["ok"]); self.assertIn("1143", r["detail"]); self.assertIn("_global/PROTON_BRIDGE_PASS", r["detail"])
        core.secret_set("_global", "PROTON_BRIDGE_PASS", "bridge-pass-xyz")
        self.addCleanup(core.secret_rm, "_global", "PROTON_BRIDGE_PASS")
        with which(), mock.patch.object(connectors.socket, "create_connection") as conn:
            r = status("proton-mail")
            self.assertTrue(r["ok"]); self.assertNotIn("bridge-pass-xyz", json.dumps(r))
            self.assertEqual([c.args[0] for c in conn.call_args_list], [("127.0.0.1", 1143), ("127.0.0.1", 1025)])

    def test_unit_template(self):
        self.assertIn("protonmail-bridge --noninteractive", (ROOT / "config" / "protonmail-bridge.service").read_text())


class Hub(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path == "/canais/test-redirect/contatos":
            self.send_response(302); self.send_header("Location", "/canais/test-ukari/contatos"); self.end_headers(); return
        ok = self.headers.get("Authorization") == "Bearer hub-s3cret" and self.path == "/canais/test-ukari/contatos"
        self.send_response(200 if ok else 401); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"[]")
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        b = json.dumps({"messageId": body["para"] + ":" + body["texto"]}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)


class WhatsApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), Hub)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_port}"
        core.secret_set("dev-raid", "HUB_SECRET", "hub-s3cret")         # the fallback place

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close(); core.secret_rm("dev-raid", "HUB_SECRET")

    def test_not_configured(self):
        with settings():
            self.assertIn("not configured", status("whatsapp")["detail"])

    def test_ok_wrong_token_redirect_and_send(self):
        with settings(whatsapp={"url": self.url, "channel": "test-ukari"}):
            self.assertEqual(status("whatsapp")["ok"], True)
            self.assertEqual(connectors.get("whatsapp").send("1@s", "oi"), "1@s:oi")
        with settings(whatsapp={"url": self.url, "channel": "test-redirect"}):
            self.assertIn("HTTP 302", status("whatsapp")["detail"])
        core.secret_set("_global", "OTHER", "wrong")
        self.addCleanup(core.secret_rm, "_global", "OTHER")
        with settings(whatsapp={"url": self.url, "channel": "test-ukari", "token_secret": "OTHER"}):
            r = status("whatsapp")
            self.assertFalse(r["ok"]); self.assertIn("401", r["detail"])

    def test_signature(self):
        body, now = b'{"a":1}', 1_800_000_000
        for momento in (str(now), str(now * 1000)):
            sig = "sha256=" + hmac.new(b"k", momento.encode() + b"." + body, hashlib.sha256).hexdigest()
            self.assertTrue(connectors.verify_signature(momento, body, sig, "k", now=now + 299))
            self.assertFalse(connectors.verify_signature(momento, body, sig, "k", now=now + 301))
            self.assertFalse(connectors.verify_signature(momento, body + b" ", sig, "k", now=now))
            self.assertFalse(connectors.verify_signature(momento, body, sig, "other", now=now))
        self.assertFalse(connectors.verify_signature("nan", body, "sha256=x", "k"))
        self.assertFalse(connectors.verify_signature(None, body, None, "k"))


class Main(unittest.TestCase):
    def run_main(self, *argv):
        out = io.StringIO()
        with which(False), settings(), contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            return connectors.main(list(argv)), out.getvalue()

    def test_list_status_login(self):
        code, out = self.run_main("--json")
        self.assertEqual(code, 0)
        self.assertEqual([r["name"] for r in json.loads(out)], ["google", "github", "proton-mail", "proton-pass", "whatsapp"])
        self.assertEqual(self.run_main("status", "github")[0], 1)
        for name in connectors.REGISTRY:
            code, out = self.run_main("login", name)
            self.assertEqual(code, 0); self.assertTrue(out.strip())
        self.assertEqual(self.run_main("login", "nope")[0], 1)

    def test_save_config_keeps_subtables(self):
        cfg = core.load_config()
        cfg["connectors"] = {"google": {"client_id_file": "/x"}, "proton-mail": {"imap_port": 1144}}
        core.save_config(cfg)
        self.assertEqual(tomllib.loads((core.HOME / "config.toml").read_text())["connectors"], cfg["connectors"])
        self.assertEqual(connectors.config("proton-mail"), {"imap_port": 1144})

    def test_save_config_keeps_lists(self):                     # a list saved as a string broke secrets auto_approve
        cfg = core.load_config()
        cfg["secrets"] = {"auto_approve": ["neodelta-next/SCM_DB_RO_URL"], "mix": [1, "a\"b", True, {"x y": [2]}], "empty": []}
        core.save_config(cfg)
        self.assertEqual(tomllib.loads((core.HOME / "config.toml").read_text())["secrets"], cfg["secrets"])


if __name__ == "__main__":
    unittest.main()
