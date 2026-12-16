"""ETA: the usual time of a project's workers, the leader's rule, and that an ETA does not swallow the real answer."""
import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import json, sys, time, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401
from raidpoint import core, crew, eta   # noqa: E402


def job(s, status="completed", **k): return {"status": status, "duration_s": s, **k}


class Eta(unittest.TestCase):
    def setUp(self):
        eta._CACHE.clear(); self.res = {"p": [job(60 * m) for m in range(1, 11)], "new": [job(600)]}
        core.update_projects(lambda db: db.update(p={"dir": "/tmp", "crew": True}, new={"dir": "/tmp", "crew": True}))
        p = mock.patch.object(crew, "results", lambda n: self.res.get(n, [])); p.start(); self.addCleanup(p.stop)

    def test_usual(self):
        self.assertEqual(eta.usual("p"), (360, 540))
        self.res["p"] += [job(9000, "failed"), job(5), job(9000, privileged=True), {"status": "completed"}]
        eta._CACHE.clear(); self.assertEqual(eta.usual("p"), (360, 540))        # only real finished work counts
        self.assertEqual(eta.usual("new"), (360, 540))                          # no history yet: every project's
        self.res = {}; eta._CACHE.clear(); self.assertIsNone(eta.usual("p"))

    def test_rule(self):
        self.assertIn("half finish within 6 min, 8 of 10 within 9 min", crew.leader_prompt("p"))
        self.res = {}; eta._CACHE.clear(); self.assertIn("ETA:", eta.rule("p")); self.assertNotIn("Real times", eta.rule("p"))

    def relay(self, text, to="human", askers=(), frm=crew.LEADER, where="p"):
        posts = [{"from": frm, "kind": "msg", "text": text, "to": to}]
        with mock.patch.object(core, "team_read", lambda p, **k: posts if p == where else []), mock.patch.object(core, "team_post") as post, \
             mock.patch.object(crew, "_state", return_value={"turn": {"since": time.time() - 60, "askers": list(askers)}}), mock.patch.object(crew, "_save_state"):
            crew.relay_reply("p", "The work is done."); return post.called

    def test_an_eta_is_not_the_answer(self):
        self.assertTrue(self.relay("[p] ETA: around 03:10, the new menu"))
        self.assertFalse(self.relay("[p] DONE: the new menu is live"))

    def test_a_note_to_luna_is_not_klebers_answer(self):
        self.assertTrue(self.relay("RESULT done", "luna", ["human"], "@p", crew.GENERAL))
        self.assertFalse(self.relay("RESULT done", "luna", ["luna"], "@p", crew.GENERAL))
        self.assertFalse(self.relay("[p] DONE: it is live", "human", ["human"]))


if __name__ == "__main__": unittest.main()
