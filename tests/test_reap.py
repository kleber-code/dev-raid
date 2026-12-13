"""the node collects finished children it no longer tracks (after a self-update they stayed zombies)"""
import os, subprocess, sys, time, unittest
from pathlib import Path
os.environ["RAIDPOINT_TESTING"] = "1"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401
from raidpoint import crew

def state(pid):
    try: return open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[0]
    except OSError: return "gone"

@unittest.skipUnless(os.path.exists("/proc/self/task"), "needs Linux /proc")
class Reap(unittest.TestCase):
    def test_untracked_zombie_is_reaped_tracked_one_is_left(self):
        lost = os.posix_spawnp("true", ["true"], dict(os.environ))   # no Popen object at all: like after execv
        kept = subprocess.Popen(["true"])
        for _ in range(100):
            if state(lost) == "Z" and state(kept.pid) == "Z": break
            time.sleep(0.05)
        self.assertEqual(state(lost), "Z")
        self.assertGreaterEqual(crew.reap_strays(known=[kept.pid]), 1)
        self.assertEqual(state(lost), "gone")
        self.assertEqual(state(kept.pid), "Z")          # a tracked child is left to its own Popen
        self.assertEqual(kept.wait(timeout=5), 0)

    def test_running_child_is_not_touched(self):
        p = subprocess.Popen(["sleep", "2"])
        crew.reap_strays(known=[])
        self.assertIsNone(p.poll()); p.kill(); p.wait()

if __name__ == "__main__": unittest.main()
