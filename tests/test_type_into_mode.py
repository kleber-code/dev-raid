"""A pane stuck in copy/view mode (scrolled back, or tmux showing config errors) used to eat the keys typed into it:
the crew marked messages delivered while the leader never saw them. type_into leaves the mode first."""
import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import sys, tempfile, time, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401
from raidpoint import core   # noqa: E402


class T(unittest.TestCase):
    def test_text_reaches_a_pane_in_copy_mode(self):
        d = tempfile.mkdtemp()
        core.update_projects(lambda db: db.__setitem__("modep", {"dir": d}))
        core.run_tmux("modep", "new-session", "-d", "-s", "modep", "-c", d, "cat")
        self.addCleanup(core.run_tmux, "modep", "kill-session", "-t", "modep")
        pid = core.run_tmux("modep", "display-message", "-p", "-t", "modep", "#{pane_id}").stdout.strip()
        core.run_tmux("modep", "copy-mode", "-t", pid)
        self.assertEqual(core.run_tmux("modep", "display-message", "-p", "-t", pid, "#{pane_in_mode}").stdout.strip(), "1")
        self.assertTrue(core.type_into("modep", pid, "hello-from-kleber"))
        time.sleep(0.5)
        self.assertEqual(core.run_tmux("modep", "display-message", "-p", "-t", pid, "#{pane_in_mode}").stdout.strip(), "0")
        self.assertIn("hello-from-kleber", core.pane_text("modep", pid))


if __name__ == "__main__":
    unittest.main()
