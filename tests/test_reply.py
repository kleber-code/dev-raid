"""Reply to a message: /api/chat and /api/phone/team accept reply_to; the agent gets a quote line, the card shows the quote."""
import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import sys, time, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401
from raidpoint import core, crew, phone   # noqa: E402


class Reply(unittest.TestCase):
    def setUp(self):
        for f in core.TEAMDIR.glob("*.jsonl"): f.unlink()
        d = core.DATA / "alpha-dir"; d.mkdir(parents=True, exist_ok=True)
        core.update_projects(lambda db: db.__setitem__("alpha", {"dir": str(d), "alias": "al"}))
        for n in ("enable", "deliver"):
            p = mock.patch.object(crew, n, return_value="queued"); p.start(); self.addCleanup(p.stop)
        self.asked = mock.patch.object(crew, "inbox_add", wraps=crew.inbox_add); self.inbox = self.asked.start(); self.addCleanup(self.asked.stop)

    def agent_says(self, text):
        return core.team_post("alpha", "@al", "human", text)

    def test_stored_and_delivered_with_the_quote(self):
        m = self.agent_says('Ship it?\nNEED: ok to merge @scm "now"' + "z" * 400)
        crew.chat("alpha", "yes, go", reply_to=m["id"])
        saved = core.team_read("alpha")[-1]
        self.assertEqual(saved["text"], "yes, go")                       # the card shows the plain text...
        rt = saved["reply_to"]
        self.assertEqual((rt["id"], rt["from"]), (m["id"], "@al"))
        self.assertLessEqual(len(rt["excerpt"]), 300)
        self.assertNotIn("@", rt["excerpt"]); self.assertNotIn("\n", rt["excerpt"]); self.assertNotIn('"', rt["excerpt"])
        sent = self.inbox.call_args[0][2]                                # ...the agent gets the quote line first
        hm = time.strftime("%H:%M", time.localtime(m["ts"]))
        self.assertTrue(sent.startswith(f'(reply to your message of {hm}: "Ship it? NEED: ok to merge scm '), sent)
        self.assertTrue(sent.endswith('")\nyes, go'))
        card = crew.feed("alpha")[-1]
        self.assertEqual(card["reply_to"]["id"], m["id"])

    def test_bad_id_is_ignored(self):
        crew.chat("alpha", "hello", reply_to="nope")
        self.assertNotIn("reply_to", core.team_read("alpha")[-1])
        self.assertEqual(self.inbox.call_args[0][2], "hello")
        crew.chat("alpha", "hello again", reply_to=None)
        self.assertEqual(self.inbox.call_args[0][2], "hello again")

    def test_commands_never_carry_a_quote(self):
        m = self.agent_says("x")
        self.assertIsNone(crew.reply_context("alpha", ""))
        with mock.patch.object(crew, "ask_master", return_value="") as ask:
            crew.chat("alpha", "/help", reply_to=m["id"])
            ask.assert_not_called()
        self.assertEqual(len(core.team_read("alpha")), 1)

    def test_phone_items(self):
        m = self.agent_says("question?")
        crew.chat("alpha", "answer", reply_to=m["id"])
        items = phone.messages("alpha")
        self.assertIsNone(items[0]["reply_to"])
        self.assertEqual(items[1]["reply_to"], {"id": m["id"], "from": "@al", "excerpt": "question?"})


if __name__ == "__main__":
    unittest.main()
