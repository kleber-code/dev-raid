"""The heavy job queue on its own lock files; the real /tmp ones are never touched."""
import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401
from raidpoint import core, heavy   # noqa: E402


class Waited(Exception): pass


class Heavy(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); self.tmp = Path(t.name); self.said = []
        self.conf = {"crew": {"heavy_slots": 2}}
        for target, name, val in ((heavy, "LOCK", str(self.tmp / "h.lock")), (core, "load_config", lambda: self.conf),
                                  (heavy, "has_room", lambda: (True, "")), (heavy.time, "sleep", mock.Mock(side_effect=Waited))):
            p = mock.patch.object(target, name, val); p.start(); self.addCleanup(p.stop)

    def take(self):
        f = heavy.acquire(self.said.append); self.addCleanup(f.close); return f

    def test_two_run_and_the_third_waits(self):
        a, b = self.take(), self.take(); self.assertEqual(self.said, [])
        self.assertEqual([Path(x.name).name for x in (a, b)], ["h.lock", "h.2.lock"])
        with self.assertRaises(Waited): self.take()
        self.assertEqual(len(self.said), 1)
        b.close(); self.assertTrue(self.take())

    def test_no_second_job_without_room(self):
        a = self.take()
        with mock.patch.object(heavy, "has_room", lambda: (False, "only 900 MB of memory free")), self.assertRaises(Waited): self.take()
        self.assertIn("900 MB", self.said[0])
        a.close()
        with mock.patch.object(heavy, "has_room", lambda: (False, "x")): self.assertTrue(self.take())     # the first always may

    def test_one_slot(self):
        self.conf["crew"]["heavy_slots"] = 1; self.take()
        with self.assertRaises(Waited): self.take()

    def test_slots_default(self):
        self.conf = {}
        for cores, n in ((4, 1), (8, 2), (None, 1)):
            with mock.patch.object(heavy.os, "cpu_count", return_value=cores): self.assertEqual(heavy.slots(), n)


class Room(unittest.TestCase):
    def test_room(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t); (p / "pressure").mkdir()
            for mb, cpu, want in ((20000, "10.00", True), (5000, "10.00", False), (20000, "80.00", False)):
                (p / "meminfo").write_text(f"MemTotal: 1 kB\nMemAvailable: {mb * 1024} kB\n")
                (p / "pressure/cpu").write_text(f"some avg10=1.00 avg60={cpu} avg300=1.00 total=1\n")
                self.assertEqual(heavy.has_room(t)[0], want)
            (p / "pressure/cpu").unlink(); self.assertFalse(heavy.has_room(t)[0])


if __name__ == "__main__": unittest.main()
