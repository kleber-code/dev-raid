"""[secrets] auto_approve: listed low-risk secrets run without a click; anything else still asks; output stays masked."""
import os, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from raidpoint import core


class T(unittest.TestCase):
    def setUp(self):
        names = ("load_config", "load_projects", "secret_names", "secret_get", "ask_approval", "pdir")
        saved = {k: getattr(core, k) for k in names}
        self.addCleanup(lambda: [setattr(core, k, v) for k, v in saved.items()])
        d = tempfile.mkdtemp()
        core.load_config = lambda: {"secrets": {"auto_approve": ["shop/DB_RO"]}}
        core.load_projects = lambda: {"shop": {"dir": d}}
        core.secret_names = lambda p: ["DB_RO", "STRIPE"]
        core.secret_get = lambda p, n: {"DB_RO": "postgres://ro:pw1@x", "STRIPE": "sk_9"}[n]
        core.pdir = lambda p: d
        self.asked = []; core.ask_approval = lambda *a, **k: (self.asked.append(a), False)[1]

    def test_listed_secret_runs_without_asking_and_is_masked(self):
        r = core.run_with_secrets("shop", "echo $DB_RO", ["DB_RO"])
        self.assertEqual(self.asked, []); self.assertEqual(r["exit"], 0); self.assertNotIn("pw1", r["stdout"])

    def test_other_or_mixed_secrets_still_ask(self):
        self.assertIn("denied", core.run_with_secrets("shop", "true", ["STRIPE"])["error"])
        self.assertIn("denied", core.run_with_secrets("shop", "true", ["DB_RO", "STRIPE"])["error"])
        self.assertEqual(len(self.asked), 2)


if __name__ == "__main__":
    unittest.main()
