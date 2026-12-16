"""who gets the "(answer to you)" copy, and no Claude Code footer in captured answers"""
import os, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("RAIDPOINT_HOME", tempfile.mkdtemp())
os.environ["RAIDPOINT_TESTING"] = "1"
from raidpoint import core, crew

SCREEN = """● Yes, the deploy is live.
  Test it at https://example.com/?page=1

※ recap: We fixed the deploy. Next: you test the
  site. (turn off recaps in /config)

────────────────────────────────────────
❯ Try "how does it work?"
────────────────────────────────────────
  5h 36% · 7d 57%
  ⏵⏵ bypass permissions on (shift+tab to cycle)
"""


class Footer(unittest.TestCase):
    def test_footer_is_removed(self):
        self.assertEqual(core.strip_footer(SCREEN), "● Yes, the deploy is live.\n  Test it at https://example.com/?page=1")
        self.assertEqual(crew.clean_screen(SCREEN), "Yes, the deploy is live.\n  Test it at https://example.com/?page=1")

    def test_normal_text_is_kept(self):
        text = "Usage is 36% now.\n---\n- 5h 36% used\n| a | b |\n  indented"
        self.assertEqual(core.strip_footer(text), text)


class Askers(unittest.TestCase):
    def test_what_expects_an_answer(self):
        for text in ("@vulnix is the build green?", "Can you send the log", "tell me the port", "me avisa quando subir",
                     "RESULT blocked\nDID: x\nNEXT: -\nNEED: the token\nREF: -", "FYI new server. Do you use it?",
                     "SAY AGAIN the branch"):
            self.assertTrue(crew.expects_answer(text), text)
        for text in ("@vulnix FYI: the server was restarted", "ACK", "WILCO 12", "HEARTBEAT_OK",
                     "RESULT done\nDID: confirm button fixed?\nNEXT: -\nNEED: -\nREF: main",
                     "STATUS working\nDID: tests", "(answer to you) shall we?", "Deployed. No reply needed.",
                     "see https://example.com/?a=1", "[scm] DONE: PR live\nASK: none"):
            self.assertFalse(crew.expects_answer(text), text)

    def _answer(self, *messages):
        """a turn started by these (from, text) -> the projects that got the "(answer to you)" copy"""
        items = [{"from": f, "text": t} for f, t in messages]
        st = {}
        with mock.patch.object(crew, "_state", lambda p: st), mock.patch.object(crew, "_save_state", lambda p, s: None), \
             mock.patch.object(core, "pane_text", lambda *a: ""), mock.patch.object(core, "team_read", lambda *a, **k: []), \
             mock.patch.object(core, "team_post"), mock.patch.object(crew, "_auto", lambda *a: None), \
             mock.patch.object(crew, "project_of", lambda n: n.lstrip("@")), mock.patch.object(crew, "alias_of", lambda p: p), \
             mock.patch.object(crew, "hop_ok", lambda *a: True), mock.patch.object(crew, "wake") as wake:
            crew._turn_start("vulnix", "%1", items)
            crew.relay_reply("vulnix", "All good.", "screen")
        return [c.args[0] for c in wake.call_args_list]

    def test_only_who_asked_gets_the_copy(self):
        self.assertEqual(self._answer(("@raid", "FYI: the hub was updated")), [])
        self.assertEqual(self._answer(("@raid", "FYI: the hub was updated"), ("@scm", "is the plugin ready?")), ["scm"])

    def test_kleber_turn_copies_nobody(self):
        self.assertEqual(self._answer(("human", "status"), ("@scm", "is the plugin ready?")), [])


class ScreenReplies(unittest.TestCase):
    TIP = ("● Reading the plan.\n✻ Scampering… (7m 44s · ↓ 7.8k tokens · thinking)\n  ⎿  Tip: Use /btw to ask a side question without\n"
           "     interrupting Claude\n" + "─" * 40 + "\n❯ \n" + "─" * 40 + "\n  ⏵⏵ bypass permissions on (shift+tab to cycle)")

    def test_a_wrapped_tip_is_not_an_answer(self):
        from raidpoint import crew
        self.assertEqual(crew.clean_screen(self.TIP), "Reading the plan.")
        self.assertEqual(crew.clean_screen("● Done:\n\n      code line\n  text"), "Done:\n\n      code line\n  text")

    def test_a_running_turn_is_not_relayed(self):
        from raidpoint import crew
        self.assertTrue(crew.still_working(self.TIP)); self.assertTrue(crew.still_working("x\n  5h 1% · esc to interrupt"))
        self.assertFalse(crew.still_working("● All good… (see above)\n✻ Cooked for 2m 10s\n❯ "))
        with mock.patch.object(crew, "_state", return_value={"turn": {"since": 1, "before": ""}}), \
             mock.patch.object(crew, "_leader_pane", return_value={"id": "%1"}), mock.patch.object(crew, "_idle_for", return_value=60), \
             mock.patch.object(core, "pane_text", return_value=self.TIP), mock.patch.object(crew, "relay_reply") as r:
            self.assertEqual(crew.relay_from_screen("p"), ""); r.assert_not_called()


if __name__ == "__main__":
    unittest.main()
