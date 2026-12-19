import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import unittest
from unittest import mock

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401
from raidpoint import core  # noqa: E402


class UsageViewTest(unittest.TestCase):
    def test_plan_with_reset_times_and_top_projects(self):
        core._USAGE_VIEW.update(t=0, val=None)
        plan = {"five_hour": {"used_percentage": 40, "resets_at": 123}, "seven_day": None, "age_s": 1}
        summary = {"24h": {"new": 30, "by_project": {"a": 20, "b": 10}}}
        with mock.patch.object(core, "usage_summary", lambda: summary), \
             mock.patch.object(core, "plan_status", lambda: plan), \
             mock.patch.object(core, "codex_plan", lambda: None):
            v = core.usage_view()
        self.assertEqual(v["claude"]["five_hour"]["resets_at"], 123)
        self.assertIsNone(v["codex"])
        self.assertEqual(v["top"][0], {"project": "a", "tokens": 20})
        self.assertEqual(v["tokens24h"], 30)

    def test_no_plan_data(self):
        core._USAGE_VIEW.update(t=0, val=None)
        with mock.patch.object(core, "usage_summary", lambda: {}), \
             mock.patch.object(core, "plan_status", lambda: None), \
             mock.patch.object(core, "codex_plan", lambda: None):
            v = core.usage_view()
        self.assertIsNone(v["claude"]); self.assertEqual(v["top"], [])


if __name__ == "__main__":
    unittest.main()
