"""Secrets and envs panel: what goes in, and that a value never comes back. Satela is mocked."""
import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import json, sys, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401
from raidpoint import core, crew, satela, web, webenv   # noqa: E402

V = "v4lue-never-shown"


class WebEnv(unittest.TestCase):
    def setUp(self):
        core.update_projects(lambda db: db.update(p={"dir": "/tmp"}, q={"dir": "/tmp", "satela_app": "shop"}))
        for n in core.secret_names("p"): core.secret_rm("p", n)

    def post(self, **b): return web.act("/api/envs", {"project": "p", "where": "secrets", **b})

    def test_secrets(self):
        self.assertEqual(self.post(set={"API_KEY": V, "PEM": "a\nb"})["names"], ["API_KEY", "PEM"])
        self.assertEqual(core.secret_get("p", "API_KEY"), V); self.assertEqual(core.secret_get("p", "PEM"), "a\nb")
        l = webenv.listing("p"); self.assertEqual((l["secrets"], l["app"], l["env"]), (["API_KEY", "PEM"], None, []))
        self.assertNotIn(V, json.dumps(l))
        self.post(remove="PEM"); self.assertEqual(core.secret_names("p"), ["API_KEY"])

    def test_bad_input_changes_nothing_and_hides_the_value(self):
        for b in ({}, {"set": {}}, {"set": {"A B": V}}, {"set": {"OK": V, "1X": V}}, {"set": {"A": " "}}, {"set": [V]}, {"remove": "../x"},
                  {"remove": "NOPE"}, {"where": "x", "set": {"A": V}}, {"set": {"A": V * 3000}}, {"project": "nope", "set": {"A": V}}):
            with self.assertRaises(ValueError, msg=str(b)[:60]) as e: self.post(**b)
            self.assertNotIn(V, str(e.exception))
        self.assertEqual(core.secret_names("p"), [])

    def test_an_agent_cannot(self):
        with mock.patch.object(crew, "is_human", return_value=False), self.assertRaises(PermissionError): self.post(set={"A": V})

    def test_app_settings(self):
        calls, posts = [], []
        def call(m, path, body=None, project=None):
            calls.append((m, path, body)); return 200, {"variaveis": ["DEBUG", "DB_PASSWORD"], "valores": {"DEBUG": "0", "DB_PASSWORD": V}}
        with mock.patch.object(satela, "call", call), mock.patch.object(core, "team_post", lambda *a, **k: posts.append(a)):
            l = webenv.listing("q"); self.assertEqual(l["env"][0], {"name": "DEBUG", "value": "0"}); self.assertNotIn(V, json.dumps(l))
            self.post(project="q", where="app", set={"NEW_KEY": V}); self.post(project="q", where="app", remove="DEBUG")
            with self.assertRaises(ValueError): self.post(project="q", where="app", set={"A": "x\ny"})
        self.assertEqual([c[2] for c in calls[1:]], [{"set": {"NEW_KEY": V}}, {"unset": ["DEBUG"]}])
        self.assertIn("changed by Kleber", str(posts)); self.assertNotIn(V, str(posts))
        with mock.patch.object(satela, "call", side_effect=satela.SatelaError("down")): self.assertEqual(webenv.listing("q")["env_error"], "down")


if __name__ == "__main__": unittest.main()
