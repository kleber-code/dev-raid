import os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
os.environ.setdefault("RAIDPOINT_HOME", tempfile.mkdtemp(prefix="rp-notify-"))   # never the real channels
os.environ.setdefault("RAIDPOINT_SECRETS", "file")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from raidpoint import core, notify, hub


class Notify(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        p = mock.patch.object(notify, "_file", lambda: self.d / "notify.jsonl"); p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(core, "whoami", lambda project=None: "luna"); p.start(); self.addCleanup(p.stop)

    def test_reports_become_events(self):
        notify.from_report("dev-raid", "[raid] DEPLOYED: the chat is orange\nIt matches Luna.\nASK: none\nhttps://raid.satela.com.br")
        notify.from_report("satela", "[satela] NEED-DECISION: use the master key?\nASK: yes or no?")
        notify.from_report("x", "[raid] DONE: nothing for the phone")
        notify.from_report("x", "just a line")
        notify.from_report("_general", "Luna update to abc1234 failed: tests; went back to the old version", "luna-deploy")
        evs = notify.t_notify_events({})["events"]
        self.assertEqual([(e["kind"], e["priority"]) for e in evs],
                         [("deployed", "normal"), ("decision", "urgent"), ("incident", "urgent")])
        self.assertEqual(evs[0]["title"], "[raid] the chat is orange")
        self.assertEqual(evs[0]["link"], "https://raid.satela.com.br")
        self.assertEqual(evs[0]["body"], "It matches Luna.")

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
