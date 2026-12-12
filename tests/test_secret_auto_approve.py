"""[secrets] auto_approve: listed low-risk secrets run without a click; anything else still asks; output stays masked."""
import os, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from raidpoint import core


class T(unittest.TestCase):
    def setUp(self):
        names = ("load_config", "load_projects", "secret_names", "secret_get", "ask_approval", "pdir", "SECRET_GRANTS", "whoami")
        saved = {k: getattr(core, k) for k in names}
        self.addCleanup(lambda: [setattr(core, k, v) for k, v in saved.items()])
        d = tempfile.mkdtemp()
        core.load_config = lambda: {"secrets": {"auto_approve": ["shop/DB_RO"]}}
        core.load_projects = lambda: {"shop": {"dir": d}}
        core.secret_names = lambda p: ["DB_RO", "STRIPE"]
        core.secret_get = lambda p, n: {"DB_RO": "postgres://ro:pw1@x", "STRIPE": "sk_9"}[n]
        core.pdir = lambda p: d
        core.SECRET_GRANTS = Path(d) / "grants.json"; core.whoami = lambda p=None: "scm-lead"
        self.asked = []; core.ask_approval = lambda *a, **k: (self.asked.append(a), False)[1]

    def test_listed_secret_runs_without_asking_and_is_masked(self):
        r = core.run_with_secrets("shop", "echo $DB_RO", ["DB_RO"])
        self.assertEqual(self.asked, []); self.assertEqual(r["exit"], 0); self.assertNotIn("pw1", r["stdout"])

    def test_other_or_mixed_secrets_still_ask(self):
        self.assertIn("denied", core.run_with_secrets("shop", "true", ["STRIPE"])["error"])
        self.assertIn("denied", core.run_with_secrets("shop", "true", ["DB_RO", "STRIPE"])["error"])
        self.assertEqual(len(self.asked), 2)

    def test_one_approval_covers_the_same_secret_for_a_while(self):
        core.ask_approval = lambda *a, **k: (self.asked.append((a, k)), True)[1]
        self.assertEqual(core.run_with_secrets("shop", "true", ["STRIPE"], "list products")["exit"], 0)
        (_, k), = self.asked
        self.assertEqual(k["timeout"], core.SECRET_WAIT); self.assertIn("scm-lead", k["title"]); self.assertIn("list products", k["title"])
        self.assertEqual(core.run_with_secrets("shop", "true", ["STRIPE"])["exit"], 0)
        self.assertEqual(len(self.asked), 1)                                   # no second tap within the window
        core.revoke_secret_grants("shop")
        core.run_with_secrets("shop", "true", ["STRIPE"]); self.assertEqual(len(self.asked), 2)

    def test_window_zero_turns_it_off(self):
        core.load_config = lambda: {"secrets": {"approve_window_min": 0}}
        core.ask_approval = lambda *a, **k: (self.asked.append(a), True)[1]
        core.run_with_secrets("shop", "true", ["STRIPE"]); core.run_with_secrets("shop", "true", ["STRIPE"])
        self.assertEqual(len(self.asked), 2)

    def test_denied_tells_the_agent_where_kleber_answers(self):
        self.assertIn("phone", core.run_with_secrets("shop", "true", ["STRIPE"])["error"])


if __name__ == "__main__":
    unittest.main()
