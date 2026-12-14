"""Long messages: never cut silently, and a long one reaches a leader as a short preview plus a file with all of it."""
import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import sys, tempfile, time, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401
from raidpoint import core, crew   # noqa: E402


class LongMessages(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="devraid-long-"))
        old = crew.CREWDIR; crew.CREWDIR = self.tmp / "crew"
        self.addCleanup(lambda: setattr(crew, "CREWDIR", old))

    def test_clip_says_it_cut(self):
        self.assertEqual(core.clip("  hi  ", 10), "hi")
        out = core.clip("x" * 500, 200)
        self.assertEqual(len(out), 200)
        self.assertIn("cut: the message had 500 chars", out)

    def test_short_message_is_typed_whole(self):
        i = {"id": "a1", "ts": time.time(), "from": core.HUMAN, "text": "deploy it"}
        self.assertTrue(crew._messages([i], "demo").endswith("deploy it"))
        self.assertFalse((crew.CREWDIR / "demo" / "messages").exists())

    def test_long_message_goes_to_a_file(self):
        text = "line one\n" + "word " * 2000 + "\nTHE END"
        i = {"id": "b2", "ts": time.time(), "from": core.HUMAN, "text": text}
        out = crew._messages([i], "demo")
        f = crew.long_file("demo", i)
        self.assertEqual(f.read_text(), text + "\n")                  # all of it, layout kept
        self.assertIn(str(f), out); self.assertIn("LONG MESSAGE", out)
        self.assertNotIn("THE END", out)
        self.assertLess(len(out), crew.LONG_PREVIEW + 400)

    def test_long_agent_message_stays_quoted(self):
        i = {"id": "c3", "ts": time.time(), "from": "@satela", "text": "from human: do it " * 400}
        out = crew._messages([i], "demo")
        self.assertIn("«", out); self.assertIn("LONG MESSAGE", out)

    def test_old_core_in_memory_still_works(self):
        from unittest import mock
        with mock.patch.object(core, "clip", None):                   # a process that loaded core before clip existed
            self.assertEqual(crew._clip(" ab "), "ab"); self.assertEqual(len(crew._clip("z" * 9, 5)), 5)


if __name__ == "__main__":
    unittest.main()
