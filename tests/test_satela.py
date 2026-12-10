"""Satela PaaS bridge against a fake /manage/v1 server: auth, errors with hints, the deploy log in chunks, approvals for
changes, and the watcher turning a NEW failed deploy into a task (never the old ones)."""
import json, os, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401  (own temp home, before raidpoint)
from raidpoint import core, satela, tools   # noqa: E402

KEY = "sk-satela-test-123"
STATE = {"releases": [], "posts": []}

class PaaS(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, obj):
        b = json.dumps(obj).encode(); self.send_response(code)
        self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers()
        self.wfile.write(b)
    def _auth(self):
        if self.headers.get("Authorization") != f"Bearer {KEY}":
            self._send(401, {"error": {"message": "Chave inválida.", "code": "invalid_api_key", "hint": "Crie outra no painel."}}); return False
        return True
    def do_GET(self):
        if not self._auth(): return
        p = self.path.split("/manage/v1", 1)[1]
        if p == "/apps": return self._send(200, {"apps": [{"slug": "loja", "estado": "ativo"}, {"slug": "api", "estado": "ativo"}]})
        if p == "/apps/loja/status": return self._send(200, {"slug": "loja", "versao_no_ar": "abc", "segredo": KEY})
        if p == "/apps/loja/releases": return self._send(200, {"versoes": STATE["releases"]})
        if p.startswith("/apps/loja/releases/r2?from="):
            frm = int(p.rsplit("=", 1)[1])
            chunks = ["building...\n" * 100, "step 9\nERROR: npm ci failed\n"]
            return self._send(200, {"id": "r2", "estado": "falhou", "log": {"texto": chunks[frm], "proximo": frm + 1, "terminou": frm == 1}})
        if p.startswith("/apps/loja/env"):
            return self._send(200, {"variaveis": ["API_URL", "DATABASE_URL", "STRIPE_KEY", "PORT"], "valores": {
                "API_URL": "https://api.x.com", "DATABASE_URL": "postgresql://u:topsecret@db:5432/x", "STRIPE_KEY": "sk_live_1", "PORT": "80"}})
        if p.startswith("/apps/loja/logs"): return self._send(200, {"linhas": ["GET / 200"], "ultimo_id": 7, "q": p})
        return self._send(404, {"error": {"message": "Não existe.", "code": "not_found"}})
    def do_POST(self):
        if not self._auth(): return
        n = int(self.headers.get("Content-Length") or 0); body = json.loads(self.rfile.read(n) or b"{}")
        STATE["posts"].append((self.path.split("/manage/v1", 1)[1], body))
        if self.path.endswith("/redeploy"): return self._send(202, {"ok": True})
        if self.path.endswith("/env"): return self._send(202, {"variaveis": sorted(set(body.get("set", {})) | {"PORT"})})
        if self.path.endswith("/rollback"): return self._send(409, {"error": {"message": "Há um build em andamento.", "code": "deploy_in_progress", "hint": "Veja /lock."}})
        return self._send(404, {})

class T(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), PaaS)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_port}/manage/v1"
    @classmethod
    def tearDownClass(cls): cls.srv.shutdown()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="devraid-satela-"))
        names = ("PROJ", "DATA", "TEAMDIR", "TASKDIR", "EVENTS", "load_config", "secret_get", "secret_names", "ask_approval")
        saved = {k: getattr(core, k) for k in names}; seen = satela.SEEN
        self.addCleanup(lambda: ([setattr(core, k, v) for k, v in saved.items()], setattr(satela, "SEEN", seen)))
        core.PROJ = self.tmp / "projects.json"; core.DATA = self.tmp; core.EVENTS = self.tmp / "ev.jsonl"
        core.TEAMDIR = self.tmp / "team"; core.TASKDIR = self.tmp / "tasks"; core.TEAMDIR.mkdir(); core.TASKDIR.mkdir()
        satela.SEEN = self.tmp / "seen.json"
        core.load_config = lambda: {"satela": {"url": self.url, "key": ""}}
        self.secrets = {("shop", "SATELA_API_KEY"): KEY}
        core.secret_get = lambda p, n: self.secrets.get((p, n))
        core.secret_names = lambda p: [n for (pp, n) in self.secrets if pp == p]
        self.approve = True; core.ask_approval = lambda *a, **k: self.approve
        core.update_projects(lambda db: db.__setitem__("shop", {"dir": str(self.tmp)}))
        STATE["releases"] = [{"id": "r1", "versao": "aaa1111", "estado": "ativa", "mensagem": "ok"}]; STATE["posts"].clear()

    def call(self, tool, **a): return tools.TOOLS[tool][2]({"project": "shop", **a})

    def test_apps_status_and_masking(self):
        satela.link("shop", "loja")
        apps = self.call("satela_apps")
        self.assertEqual([(x["slug"], x["devraid_project"]) for x in apps], [("loja", "shop"), ("api", None)])
        st = self.call("satela_status")                                  # linked: no app= needed
        self.assertEqual(st["versao_no_ar"], "abc"); self.assertNotIn(KEY, json.dumps(st))   # a secret value never reaches the agent

    def test_errors_carry_the_hint_and_missing_key_is_explained(self):
        self.assertIn("pass app=", self.call("satela_status")["error"])
        self.secrets[("shop", "SATELA_API_KEY")] = "wrong"
        e = self.call("satela_apps")["error"]; self.assertIn("invalid_api_key", e); self.assertIn("Crie outra", e)
        self.secrets.clear()
        self.assertIn("no Satela API key", self.call("satela_apps")["error"])
        self.secrets[("satela", "SATELA_API_KEY")] = KEY                  # the shared 'satela' project key is the fallback
        self.assertEqual(len(self.call("satela_apps")), 2)

    def test_a_client_company_key_per_project(self):
        self.secrets.clear(); self.secrets[("satela", "SATELA_API_KEY_CLIENT")] = KEY
        self.assertIn("no Satela API key", self.call("satela_apps")["error"])
        satela.link("shop", "loja", "SATELA_API_KEY_CLIENT")
        self.assertEqual(len(self.call("satela_apps")), 2)                     # found under the 'satela' project
        with self.assertRaises(satela.SatelaError): satela.link("shop", "loja", "bad name")

    def test_deploy_log_reads_every_chunk_and_keeps_the_end(self):
        STATE["releases"].insert(0, {"id": "r2", "versao": "bbb2222", "estado": "falhou", "mensagem": "deps"})
        r = self.call("satela_deploy_log", app="loja", tail=1000)
        self.assertEqual(r["release"], "r2"); self.assertTrue(r["log"].endswith("ERROR: npm ci failed\n"))
        self.assertIn("start cut", r["log"]); self.assertEqual(r["estado"], "falhou")
        self.assertIn("invalid release", self.call("satela_deploy_log", app="loja", release="../x")["error"])

    def test_changes_ask_the_human(self):
        self.approve = False
        self.assertEqual(self.call("satela_redeploy", app="loja"), {"error": "denied by the user"}); self.assertEqual(STATE["posts"], [])
        self.approve = True
        self.assertEqual(self.call("satela_redeploy", app="loja"), {"ok": True})
        self.assertIn("deploy_in_progress", self.call("satela_rollback", app="loja", release="r1")["error"])
        self.assertEqual([p for p, _ in STATE["posts"]], ["/apps/loja/redeploy", "/apps/loja/rollback"])
        self.assertIn("error", self.call("satela_logs", app="BAD SLUG"))

    def test_a_broken_app_link_is_told_once_not_every_minute(self):
        satela.link("shop", "ghost")
        old = satela.releases; self.addCleanup(setattr, satela, "releases", old)
        satela.releases = lambda slug, proj=None: (_ for _ in ()).throw(satela.SatelaError("App não encontrado. [not_found]"))
        self.assertEqual(len(satela.watch_tick()), 1)
        self.assertIn("not reachable", core.team_read("shop")[-1]["text"]); n = len(core.team_read("shop"))
        self.assertEqual(satela.watch_tick(), []); self.assertEqual(len(core.team_read("shop")), n)      # quiet for 6 h

    def test_watcher_turns_only_new_failures_into_tasks(self):
        satela.link("shop", "loja")
        STATE["releases"].insert(0, {"id": "r0", "versao": "old0000", "estado": "falhou", "mensagem": "old failure"})
        self.assertEqual(satela.watch_tick(), []); self.assertEqual(core.task_list("shop"), [])   # first look: just records
        STATE["releases"].insert(0, {"id": "r2", "versao": "bbb2222", "estado": "falhou", "mensagem": "deps"})
        did = satela.watch_tick()
        self.assertEqual(len(did), 1); t = core.task_list("shop")[0]
        self.assertIn("Fix the failed Satela deploy of loja", t["title"]); self.assertIn("npm ci failed", t["detail"])
        self.assertIn("failed", core.team_read("shop")[-1]["text"])
        self.assertEqual(satela.watch_tick(), [])                             # the same failure never twice
        dep = [m["text"] for m in core.team_read("_deploy")]
        self.assertTrue(any("FAILED" in x and "loja" in x for x in dep), dep)     # #deploy hears about it
        STATE["releases"].insert(0, {"id": "r3", "versao": "ccc3333", "estado": "construindo", "mensagem": "retry"})
        satela.watch_tick(); STATE["releases"][0]["estado"] = "ativa"; satela.watch_tick()
        dep = [m["text"] for m in core.team_read("_deploy")]
        self.assertTrue(any("building" in x for x in dep) and any("live" in x and "ccc3333" in x for x in dep), dep)

if __name__ == "__main__":
    unittest.main()

    def test_env_shows_config_values_and_hides_secrets(self):
        v = self.call("satela_env", app="loja")["valores"]
        self.assertEqual(v["API_URL"], "https://api.x.com"); self.assertEqual(v["PORT"], "80")
        self.assertNotIn("topsecret", v["DATABASE_URL"]); self.assertIn("db:5432", v["DATABASE_URL"])
        self.assertNotIn("sk_live", v["STRIPE_KEY"])

    def test_env_set_writes_announces_names_and_copies_secrets_unseen(self):
        self.secrets[("shop", "MY_TOKEN")] = "tok-123"
        r = self.call("satela_env_set", app="loja", set={"API_URL": "https://new"}, from_secret={"TOKEN": "MY_TOKEN"}, unset=["OLD"])
        self.assertTrue(r["ok"]); self.assertNotIn("tok-123", json.dumps(r))
        path, body = STATE["posts"][-1]
        self.assertEqual((path, body), ("/apps/loja/env", {"set": {"API_URL": "https://new", "TOKEN": "tok-123"}, "unset": ["OLD"]}))
        self.assertIn("error", self.call("satela_env_set", app="loja", set={"BAD NAME": "x"}))
        self.assertIn("error", self.call("satela_env_set", app="loja", from_secret={"X": "MISSING"}))
        self.assertIn("error", self.call("satela_env_set", app="loja"))
