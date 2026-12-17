import os, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401  (own temp home, before raidpoint)
from raidpoint import core, notify, hub


class Notify(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        p = mock.patch.object(notify, "_file", lambda: self.d / "notify.jsonl"); p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(core, "whoami", lambda project=None: "luna"); p.start(); self.addCleanup(p.stop)

    def test_reports_become_events(self):
        notify.from_report("dev-raid", "[raid] DEPLOYED: the chat is orange\nIt matches Luna.\nASK: none\nhttps://raid.satela.com.br")
        notify.from_report("satela", "[satela] NEED-DECISION: use the master key?\nASK: yes or no?")
        notify.from_report("x", "[raid] NOTE: nothing for the phone")
        notify.from_report("x", "just a line")
        notify.from_report("_general", "Luna update to abc1234 failed: tests; went back to the old version", "luna-deploy")
        evs = notify.t_notify_events({})["events"]
        self.assertEqual([(e["kind"], e["priority"]) for e in evs],
                         [("deployed", "normal"), ("decision", "urgent"), ("incident", "urgent")])
        self.assertEqual(evs[0]["title"], "[raid] the chat is orange")
        self.assertEqual(evs[0]["link"], "https://raid.satela.com.br")
        self.assertEqual(evs[0]["body"], "It matches Luna.")

    def test_a_deploy_start_is_not_a_deployed_event(self):
        for who, text in (("luna-deploy", "Luna deploying abcdef012345 (Fix a failed send)"),
                          ("root-deploy", "Satela deploying abcdef012345")):
            self.assertIsNone(notify.from_report("_general", text, who))
        self.assertEqual(notify.t_notify_events({})["events"], [])

    def test_since_and_ack(self):
        for i in range(3): notify.emit("approval", "urgent", "p", f"t{i}")
        r = notify.t_notify_events({"since_id": 1})
        self.assertEqual([e["id"] for e in r["events"]], [2, 3]); self.assertEqual(r["last_id"], 3)
        self.assertTrue(notify.t_notify_ack({"id": 2})["ok"])
        self.assertTrue(notify.events()["events"][1]["acked"])
        self.assertFalse(notify.t_notify_ack({"id": 99})["ok"])

    def test_luna_only(self):
        with mock.patch.object(core, "whoami", lambda project=None: "satela-lead"):
            with self.assertRaises(ValueError): notify.t_notify_events({})
        self.assertTrue({"notify_events", "notify_ack"} <= hub.HUB_TOOLS)

    def test_approval_emits(self):
        with mock.patch.object(core, "REQDIR", self.d):
            core.ask_approval("connector", "p", "send WhatsApp", timeout=0, tool="whatsapp_send")
        self.assertEqual(notify.events()["events"][-1]["kind"], "approval")


if __name__ == "__main__":
    unittest.main()


class Sources(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        for name, val in (("_file", lambda: self.d / "notify.jsonl"), ("_state_file", lambda: self.d / "st.json")):
            p = mock.patch.object(notify, name, val); p.start(); self.addCleanup(p.stop)
        notify._tick.update(load=0.0, pr=0.0, hot=0)

    def test_overload_needs_two_checks_and_cools_down(self):
        with mock.patch.object(notify, "_overloaded", lambda: (True, "load 9.0 on 2 CPUs")):
            self.assertIsNone(notify.check_load(100000))
            self.assertEqual(notify.check_load(100060)["kind"], "incident")
            self.assertIsNone(notify.check_load(100120))                   # cooldown
            self.assertIsNotNone(notify.check_load(100060 + notify.INCIDENT_COOLDOWN + 1))
        with mock.patch.object(notify, "_overloaded", lambda: (False, "")):
            notify.check_load(9999); self.assertEqual(notify._tick["hot"], 0)

    def test_prs_once_and_only_for_kleber(self):
        from raidpoint import prs
        items = [{"project": "satela", "number": 5, "title": "big change", "url": "u5", "luna_can_approve": False},
                 {"project": "satela", "number": 6, "title": "tiny", "luna_can_approve": True},
                 {"project": "scm", "number": 7, "title": "wip", "draft": True}]
        with mock.patch.object(prs, "inbox", lambda *a, **k: items):
            self.assertEqual([e["title"] for e in notify.check_prs()], ["PR waits for you: big change"])
            self.assertEqual(notify.check_prs(), [])


class Digest(unittest.TestCase):
    """Kleber 17/12: done/deployed reports go to Luna's summary, not to his phone; decisions still push"""
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        p = mock.patch.object(notify, "_file", lambda: self.d / "n.jsonl"); p.start(); self.addCleanup(p.stop)

    def test_quiet_kinds_marked(self):
        with mock.patch.object(core, "load_config", lambda: {}):
            d = notify.emit("deployed", "normal", "p", "a"); t = notify.emit("task_done", "normal", "p", "b")
            q = notify.emit("decision", "urgent", "p", "c"); a = notify.emit("approval", "urgent", "p", "d")
            f = notify.emit("incident", "urgent", "p", "e")
        self.assertTrue(d["digest"] and t["digest"])
        for e in (q, a, f): self.assertNotIn("digest", e)

    def test_config_overrides(self):
        with mock.patch.object(core, "load_config", lambda: {"notify": {"digest_kinds": []}}):
            self.assertNotIn("digest", notify.emit("deployed", "normal", "p", "a"))
        with mock.patch.object(core, "load_config", lambda: {"notify": {"digest_kinds": ["decision"]}}):
            self.assertNotIn("digest", notify.emit("decision", "urgent", "p", "a"))   # urgent never goes quiet

    def test_no_desktop_fallback_for_digest(self):
        with mock.patch.object(core, "load_config", lambda: {}):
            notify.emit("done", "normal", "p", "a"); b = notify.emit("blocked", "urgent", "p", "b")
        self.assertEqual([e["id"] for e in notify.unacked(now=time.time() + 300)], [b["id"]])


class Fallback(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        p = mock.patch.object(notify, "_file", lambda: self.d / "n.jsonl"); p.start(); self.addCleanup(p.stop)

    def test_only_old_unacked(self):
        a = notify.emit("blocked", "normal", "p", "a"); b = notify.emit("approval", "urgent", "p", "b")
        notify.ack(a["id"])
        self.assertEqual(notify.unacked(now=time.time()), [])                       # too new
        self.assertEqual([e["id"] for e in notify.unacked(now=time.time() + 300)], [b["id"]])
        self.assertEqual(notify.unacked(now=time.time() + 7200), [])                # too old
