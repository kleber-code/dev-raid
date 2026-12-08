"""`raidpoint rpc`: o que o app do celular pede por SSH, contra um tmux de verdade num socket próprio."""
import io, json, os, subprocess, sys, tempfile, time, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("RAIDPOINT_HOME", tempfile.mkdtemp(prefix="devraid-test-mob-"))
os.environ.setdefault("RAIDPOINT_SOCKET", "rp-test-mobile")
sys.path.insert(0, str(ROOT))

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
        saved = core.TMUX, core.PROJ
        tmp = Path(tempfile.mkdtemp(prefix="devraid-test-mob-"))
        core.TMUX = ["tmux", "-L", f"rp-test-mobile-{os.getpid()}", "-f", "/dev/null"]
        core.PROJ = tmp / "projects.json"
        self.addCleanup(lambda: (setattr(core, "TMUX", saved[0]), setattr(core, "PROJ", saved[1])))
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


if __name__ == "__main__":
    unittest.main()
