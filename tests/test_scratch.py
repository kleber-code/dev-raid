"""Scratch cleanup on a fake tree and a fake /proc. The real /tmp is never touched."""
import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import os, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401  (own temp home, before raidpoint)
from raidpoint import core, scratch   # noqa: E402

NOW = time.time()
OLD = NOW - 30 * 3600


class Scratch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.tmp = Path(tmp.name).resolve()
        self.base = self.tmp / "s"; self.proc = self.tmp / "proc"; self.proc.mkdir(); self.posts = []
        for target, name, value in ((core, "DATA", self.tmp), (core, "EVENTS", self.tmp / "ev.jsonl"),
                                    (scratch, "usage_pct", lambda p: 10),
                                    (core, "team_post", lambda p, f, to, text, kind="msg": self.posts.append(text))):
            p = mock.patch.object(target, name, value); p.start(); self.addCleanup(p.stop)

    def folder(self, name, age=OLD, newer=None):
        d = self.base / name / "scratchpad"; d.mkdir(parents=True)
        (d / "a.bin").write_bytes(b"x" * 10000)
        for p in (d / "a.bin", d, d.parent): os.utime(p, (age, age))
        if newer:
            (d / "b").write_text("y"); os.utime(d / "b", (newer, newer)); os.utime(d, (age, age))
        return d.parent

    def process(self, pid, **links):
        d = self.proc / str(pid); (d / "fd").mkdir(parents=True)
        if "cwd" in links: (d / "cwd").symlink_to(links["cwd"])
        if "fd" in links: (d / "fd" / "3").symlink_to(links["fd"])

    def test_only_old_folders_that_nothing_has_open_are_removed(self):
        old, fresh_file = self.folder("old"), self.folder("fresh", newer=NOW - 60)
        cwd, fd, like = self.folder("cwd"), self.folder("fd"), self.folder("ol")
        self.process(1, cwd=cwd / "scratchpad"); self.process(2, fd=fd / "scratchpad" / "a.bin")
        self.process(3, cwd=str(like) + "-other")
        outside = self.tmp / "keep"; outside.mkdir(); (self.base / "link").symlink_to(outside)
        gone = scratch.clean(self.base, self.proc, NOW)
        self.assertEqual([n for n, _ in gone], ["ol", "old"]); self.assertGreaterEqual(gone[1][1], 10000)
        self.assertFalse(old.exists())
        for d in (fresh_file, cwd, fd, outside): self.assertTrue(d.exists(), d)

    def test_hourly_logs_and_warns_over_80_percent(self):
        self.folder("old")
        with mock.patch.object(scratch, "usage_pct", lambda p: 85):
            out = scratch.tick(NOW, self.base, self.proc)
            self.assertIn("removed 1", out[0]); self.assertEqual(len(self.posts), 1); self.assertIn("85%", self.posts[0])
            self.folder("old2")
            self.assertEqual(scratch.tick(NOW + 600, self.base, self.proc), [])          # not within the hour
            scratch.tick(NOW + 3700, self.base, self.proc)
            self.assertEqual(len(self.posts), 1)                                         # no warning every hour
        self.assertIn('"ScratchClean"', (self.tmp / "ev.jsonl").read_text())

    def test_tests_never_clean_the_real_tmp(self):
        with mock.patch.object(scratch, "clean") as clean:
            self.assertEqual(scratch.tick(NOW), []); clean.assert_not_called()


if __name__ == "__main__":
    unittest.main()
