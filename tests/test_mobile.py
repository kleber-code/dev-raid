"""`devraid rpc`: o que o app do celular pede por SSH, contra um tmux de verdade num socket próprio."""
import io, json, os, subprocess, sys, tempfile, time, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("RAIDPOINT_SOCKET", "rp-test-mobile")
sys.path.insert(0, str(ROOT))

sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401  (own temp home, before raidpoint)
from raidpoint import core, mobile


def rpc(path, body=None, raw=None):
    out = io.StringIO()
    mobile.main(io.StringIO(raw if raw is not None else json.dumps({"path": path, "body": body})), out)
    r = json.loads(out.getvalue())
    return r["code"], r["json"]


class Rpc(unittest.TestCase):
    def setUp(self):
        # When the whole suite runs, another test module imports core first, so the env vars above come too late:
        # core.TMUX would still point at the user's real "tp" server and kill-server below would close every pane.
        # Point core at a private socket and projects file explicitly.
        names = ("TMUX", "PROJ", "TEAMDIR", "REQDIR", "TASKDIR", "EVENTS")
        saved = {k: getattr(core, k) for k in names}
        tmp = Path(tempfile.mkdtemp(prefix="devraid-test-mob-"))
        core.TMUX = ["tmux", "-L", f"rp-test-mobile-{os.getpid()}", "-f", "/dev/null"]
        core.PROJ = tmp / "projects.json"; core.EVENTS = tmp / "events.jsonl"
        for k in ("TEAMDIR", "REQDIR", "TASKDIR"):
            d = tmp / k.lower(); d.mkdir(); setattr(core, k, d)
        self.addCleanup(lambda: [setattr(core, k, v) for k, v in saved.items()])
        self.dir = tempfile.mkdtemp(prefix="devraid-mob-")
        core.update_projects(lambda db: db.__setitem__("demo", {"dir": self.dir, "startup": []}))
        self.addCleanup(lambda: subprocess.run(core.TMUX + ["kill-server"], capture_output=True))
        self.addCleanup(lambda: core.update_projects(lambda db: db.pop("demo", None)))

    def test_status_e_projetos(self):
        self.assertEqual(rpc("/status")[0], 200)
        code, j = rpc("/raid/projects")
        self.assertEqual(code, 200)
        self.assertIn("demo", [p["nome"] for p in j["projetos"]])

    def test_pedidos_ruins_viram_resposta(self):
        self.assertEqual(rpc("/chat", {"text": "oi"})[0], 404)
        self.assertEqual(rpc("", raw="isto não é json")[0], 400)
        self.assertEqual(rpc("", raw="[1]")[0], 400)
        self.assertEqual(rpc("/raid/output?projeto=nao-existe&painel=%250")[0], 400)

    def test_nao_digita_em_terminal_comum(self):
        subprocess.run(core.TMUX + ["new-session", "-d", "-s", core.sess("demo"), "-c", self.dir, "sh"], check=True)
        time.sleep(0.3)
        pane = rpc("/raid/projects")[1]["projetos"][0]["paineis"][0]["id"]
        marca = Path(self.dir) / "nao-devia-existir"
        for path, body in (("/raid/send", {"text": f"touch {marca}"}), ("/raid/key", {"tecla": "enter"})):
            code, j = rpc(path, {"projeto": "demo", "painel": pane, **body})
            self.assertEqual(code, 400, j)
        time.sleep(0.3)
        self.assertFalse(marca.exists())


    def test_inbox_and_approve_for_notifications(self):
        import uuid
        t0 = time.time() - 1
        core.team_post("demo", "Bob", "human", "task 1 done")
        core.team_post("demo", "human", "Bob", "thanks")                     # my own message: not a notification
        rid = uuid.uuid4().hex[:10]
        (core.REQDIR / f"{rid}.json").write_text(json.dumps({"id": rid, "kind": "send", "project": "demo", "detail": "x",
                                                             "status": "pending", "ts": time.time()}))
        code, j = rpc(f"/raid/inbox?desde={t0}")
        self.assertEqual(code, 200)
        self.assertEqual([m["text"] for m in j["mensagens"]], ["task 1 done"]); self.assertEqual(j["mensagens"][0]["projeto"], "demo")
        self.assertEqual([r["id"] for r in j["pedidos"]], [rid])
        self.assertEqual(rpc(f"/raid/inbox?desde={j['agora']}")[1]["mensagens"], [])   # nothing new since
        self.assertEqual(rpc("/raid/approve", {"id": rid, "ok": True})[0], 200)
        self.assertEqual(json.loads((core.REQDIR / f"{rid}.json").read_text())["status"], "approved")
        self.assertEqual(rpc("/raid/approve", {"id": "nope", "ok": True})[0], 400)


if __name__ == "__main__":
    unittest.main()
