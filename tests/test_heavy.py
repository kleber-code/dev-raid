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

    def test_a_third_only_with_extra_room(self):
        self.conf["crew"]["heavy_slots"] = 4; self.take(); self.take()
        with mock.patch.object(heavy, "has_extra", lambda js: (False, "70% of the CPU is in use")), self.assertRaises(Waited): self.take()
        self.assertIn("70%", self.said[0])
        with mock.patch.object(heavy, "has_extra", lambda js: (True, "")): self.assertIn("h.3.lock", self.take().name)

    def test_one_slot(self):
        self.conf["crew"]["heavy_slots"] = 1; self.take()
        with self.assertRaises(Waited): self.take()

    def test_slots_default(self):
        self.conf = {}
        for cores, n in ((4, 1), (8, 4), (None, 1)):
            with mock.patch.object(heavy.os, "cpu_count", return_value=cores): self.assertEqual(heavy.slots(), n)


class Queue(unittest.TestCase):
    def job(self, pid, project, running=False): return {"pid": pid, "start": pid, "running": running, "project": project}

    def test_projects_take_turns_and_the_oldest_goes_first(self):
        js = [self.job(1, "a", True), self.job(2, "a"), self.job(3, "a"), self.job(4, "b"), self.job(5, "a"), self.job(6, "b")]
        self.assertEqual([j["pid"] for j in heavy.queue(js)], [4, 2, 6, 3, 5])
        with mock.patch.object(heavy, "slots", return_value=2):
            self.assertEqual([p for p in range(2, 7) if heavy.my_turn(js, p)], [4])
            self.assertTrue(heavy.my_turn(js, 99)); self.assertTrue(heavy.my_turn([], 1))

    def test_label_hides_folders_and_passwords(self):
        p, a, w = heavy._label(["bash", "/tmp/x/test.sh", "/h/workspaces/shop-wt/w-menu-1/app", "API_KEY=abc123", "--password", "hunter2"], "/h")
        self.assertEqual((p, a), ("shop", "w-menu")); self.assertIn("test.sh app", w)
        self.assertNotIn("abc123", w); self.assertNotIn("hunter2", w); self.assertNotIn("/", w)
        self.assertEqual(heavy._label(["make"], "/h/workspaces/dev-raid")[:2], ("dev-raid", ""))

    def test_a_real_job_is_seen(self):
        with tempfile.TemporaryDirectory() as t:
            lock = str(Path(t) / "h.lock"); f = heavy._try(lock); self.addCleanup(f.close)
            self.assertEqual([j["pid"] for j in heavy.jobs(lock=lock) if j["running"]], [_os.getpid()])


class Use(unittest.TestCase):
    def test_cpu_use_counts_stolen_time_and_needs_five_seconds(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(heavy, "_CPU", []):
            def at(now, *v): (Path(t) / "stat").write_text("cpu " + " ".join(map(str, v)) + " 0 0\n"); return heavy.cpu_use(t, now)
            self.assertIsNone(at(100, 0, 0, 0, 0, 0, 0, 0, 0)); self.assertIsNone(at(102, 10, 0, 0, 10, 0, 0, 0, 0))
            self.assertEqual(at(106, 30, 0, 10, 50, 0, 0, 0, 10), 50)

    def test_extra(self):
        old, new = [{"running": True, "since": 0}], [{"running": True, "since": heavy.time.time()}]
        for cpu, mem, js, want in ((40, 30, old, True), (60, 30, old, False), (40, 75, old, False), (None, 30, old, False), (40, 30, new, False)):
            with mock.patch.object(heavy, "cpu_use", lambda: cpu), mock.patch.object(heavy, "mem_use", lambda: mem), \
                 mock.patch.object(heavy, "has_room", lambda: (True, "")): self.assertEqual(heavy.has_extra(js)[0], want, (cpu, mem))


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
