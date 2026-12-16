"""[general] timezone: dev raid's clock and its agents', never the machine's."""
import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import os, subprocess, sys, time, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401
from raidpoint import core, crew   # noqa: E402

TZ = "America/Fortaleza"


class Timezone(unittest.TestCase):
    def setUp(self):
        old, name = os.environ.get("TZ"), core._TZ["name"]
        def back():
            os.environ.pop("TZ", None) if old is None else os.environ.__setitem__("TZ", old)
            time.tzset(); core._TZ["name"] = name
        self.addCleanup(back); core._TZ["name"] = ""

    def test_set(self):
        with mock.patch.object(core, "load_config", return_value={"general": {"timezone": TZ}}): self.assertEqual(core.use_timezone(), TZ)
        self.assertEqual(time.strftime("%d %H:%M", time.localtime(1797397740)), "16 02:09")      # 05:09 UTC
        self.assertIn("UTC-03:00", core.clock_rule()); self.assertIn(core.clock_rule(), core.working_rules(git=False))
        out = subprocess.run(["sh", "-c", core.agent_shell_cmd("date +%Z%z").split("; exec")[0]], capture_output=True, text=True,
                             env={**os.environ, "TZ": "UTC", "SHELL": "/bin/sh"}).stdout
        self.assertIn("-0300", out)                                       # an agent in an older tmux server gets it too

    def test_unset_or_wrong_changes_nothing(self):
        before = (os.environ.get("TZ"), time.tzname)
        for name in ("", "Mars/Base", "../etc/passwd"):
            with mock.patch("sys.stderr"): self.assertEqual(core.use_timezone(name), "")
        self.assertEqual((os.environ.get("TZ"), time.tzname), before)
        self.assertEqual(core.clock_rule(), ""); self.assertNotIn("TZ=", core.agent_shell_cmd("x"))

    def test_quiet_hours_follow_it(self):
        core.use_timezone(TZ)
        with mock.patch.object(crew, "cfg", return_value={"autonomy": True, "master": "m", "quiet": "23-7"}), \
             mock.patch.object(crew, "_patrol_file", side_effect=AssertionError("not quiet")):
            self.assertEqual(crew.patrol(1797397740), "")                 # 02:09 there
            with self.assertRaises(AssertionError): crew.patrol(1797397740 + 6 * 3600)        # 08:09 there


if __name__ == "__main__": unittest.main()
