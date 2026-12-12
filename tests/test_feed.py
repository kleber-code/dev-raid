"""The readable shape of channel messages (crew.parse_message / crew.feed). Samples are shortened copies of real
messages from the team channels."""
import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401  (own temp home, before raidpoint)
from raidpoint import core, crew   # noqa: E402

RESULT = """RESULT done
DID: PR #44 rebased on main c22a697; App.tsx conflict resolved.
NEXT: -
NEED: decision on @raid's question: double approval (Luna + hub)?
REF: PR #44, agent/w-w-metas-1@d16f808"""
STATUS = """STATUS working
DID: spawned w-212126 for MP webhook follow-ups.
NEXT: review its branch, open PR (no merge, no tag).
NEED: -
REF: worker w-212126"""
CEO = """[raid] DONE: live progress for @root/@home — PR https://github.com/kleber-code/dev-raid/pull/7 (not merged)
Every ~30 s new lines appear in #_root/#_home, dimmed.
Needs the update on the VPS AND on your PC node.
ASK: Merge #7?"""
DECISION = """[satela] NEED-DECISION: container log limits ready (PR #123, CI green)
Every container now keeps at most 3 log files of 10 MB each.
ASK: can I merge PR #123?"""
WORKER = """[worker w-super-live completed]
task: Task 3479f0 (HIGH priority): live progress for super sessions.
Read first: bin/raid
branch: agent/w-super-live-1
summary: PR https://github.com/kleber-code/dev-raid/pull/7 (not merged): @root/@home send live lines.
Hub endpoint checks the session.
evidence: test_crew 31 OK; test_live 6 OK
checks: ok `python3 -m py_compile raidpoint/*.py`
next: Review/merge PR 7.
diff vs main: 12 files, +181 -15
(claude:sonnet, 363s)"""


def show(text, kind="msg"):
    return crew.parse_message(text, kind, "Lead")


class Parse(unittest.TestCase):
    def test_agent_report(self):
        d = show(RESULT, "mention")
        self.assertEqual((d["kind"], d["status"], d["next"], d["highlight"]), ("report", "done", "", "question"))
        self.assertTrue(d["need"].startswith("decision on @raid"))
        self.assertEqual(d["ref"], "PR #44, agent/w-w-metas-1@d16f808")
        d = show("@suna-dev " + STATUS)
        self.assertEqual((d["status"], d["need"], d.get("highlight")), ("working", "", None))

    def test_report_with_long_fields_is_not_collapsed_and_keeps_continuations(self):
        d = show("RESULT partial\nDID: " + "x" * 900 + "\nmore of it\nNEXT: -\nNEED: -\nREF: -")
        self.assertEqual((d["kind"], d.get("collapsed")), ("report", None))
        self.assertTrue(d["did"].endswith("\nmore of it"))

    def test_report_to_kleber(self):
        d = show(CEO)
        self.assertEqual((d["status"], d["alias"], d["ask"], d["highlight"]), ("done", "raid", "Merge #7?", "question"))
        self.assertIn("Needs the update", d["body"]); self.assertNotIn("ASK", d["body"])
        d = show(DECISION)
        self.assertEqual((d["status"], d["highlight"]), ("need-decision", "question"))
        d = show("[raid] DONE: idle — board empty.\nASK: none")
        self.assertEqual((d["ask"], d.get("highlight")), ("", None))

    def test_worker_result(self):
        d = show(WORKER, "mention")
        self.assertEqual((d["kind"], d["worker"], d["status"], d["branch"]), ("worker", "w-super-live", "completed", "agent/w-super-live-1"))
        self.assertEqual(d["pr_url"], "https://github.com/kleber-code/dev-raid/pull/7")
        self.assertIn("Hub endpoint", d["summary"]); self.assertNotIn("claude:sonnet", d["evidence"] + d["next"])
        self.assertIn("test_crew 31 OK", d["evidence"]); self.assertIn("12 files", d["evidence"])
        self.assertEqual(d["next"], "Review/merge PR 7.")
        self.assertTrue(d["task"].startswith("Task 3479f0"))

    def test_reactions(self):
        for text, word in (("ACK", "ACK"), ("@raid WILCO store audit (task a7fa5e)\nREF: worker w-1", "WILCO"),
                           ("UNABLE no access to the panel", "UNABLE"), ("SAY AGAIN which PR?", "SAY AGAIN"),
                           ("HEARTBEAT_OK", "HEARTBEAT_OK")):
            d = show(text)
            self.assertEqual((d["kind"], d["word"]), ("reaction", word), text)
        self.assertEqual(show("WILCO audit\nREF: worker w-1")["text"], "audit REF: worker w-1")

    def test_long_prompt_is_collapsed(self):
        d = show("New task from Kleber: Luna web app UI.\n" + "- detail\n" * 8)
        self.assertEqual((d["kind"], d["collapsed"], d["preview"]), ("text", True, "New task from Kleber: Luna web app UI."))
        d = show("a" * 500)
        self.assertTrue(d["collapsed"]); self.assertEqual(len(d["preview"]), crew.PREVIEW_CHARS)
        self.assertNotIn("collapsed", show("a short note"))
        d = show("long\n" * 10 + "ASK: Should I start now?")
        self.assertEqual((d["ask"], d["highlight"], d["collapsed"]), ("Should I start now?", "question", True))

    def test_approval_requests_are_questions(self):
        d = show("asks for @root (the VPS as root) for 5 min: check disk — answer /allow @root or /deny @root", "privilege")
        self.assertEqual(d["highlight"], "question")
        self.assertNotIn("highlight", show("started @root for 5 min: check disk", "privilege"))

    def test_result_header_to_kleber_is_a_report(self):              # "[scm] RESULT: ..." (seen on #neodelta-next)
        d = crew.parse_message("[scm] RESULT: PR #35 live\nneodelta-api v30.\nASK: none")
        self.assertEqual((d["kind"], d["status"], d["alias"], d["title"]), ("report", "done", "scm", "PR #35 live"))
        self.assertNotIn("highlight", d)

    def test_task_panel_on_screen_is_not_a_reply(self):              # Claude Code's background-task panel
        junk = "▝▝   ▝▝   1 awaiting input · 1 completed\n\n  Needs input\n\n  Completed"
        self.assertEqual(crew.clean_screen(junk), "")
        self.assertEqual(crew.clean_screen("Merged it.\nCompleted the deploy at 00:53."), "Merged it.\nCompleted the deploy at 00:53.")

    def test_recap_and_usage_line_are_not_a_reply(self):             # seen on #vulnix-studio 12/12
        screen = ("Does the test say OK?\n\n※ recap: We're getting your OBS plugin ready.\n  Next: answer /allow on the two\n"
                  "  requests. (turn off recaps in /config)\n\n  5h 36% · 7d 57%")
        self.assertEqual(crew.clean_screen(screen), "Does the test say OK?")

    def test_named_image_becomes_a_file(self):
        d = Path(tempfile.mkdtemp()); (d / "docs" / "fotos").mkdir(parents=True)
        png = b"\x89PNG\r\n\x1a\n" + b"0" * 32
        (d / "docs" / "fotos" / "pagina-ia.png").write_bytes(png)
        core.update_projects(lambda db: db.__setitem__("imgp", {"dir": str(d)}))
        from raidpoint import files
        self.assertEqual(files.mentioned_images("imgp", "see fotos/pagina-ia.png and nope.png"), [str(d / "docs" / "fotos" / "pagina-ia.png")])
        self.assertEqual(files.mentioned_images("imgp", "no image here, v1.2 png"), [])

    def test_malformed_is_plain_text(self):
        for text in ("", "STATUS? one line, nothing else", "RESULT maybe\nDID: x", "result done", "ACKNOWLEDGED",
                     "ack", "ACK\nand then a normal second line", "[worker ] x", "[raid] FINISHED: no", "(answer to you) all good",
                     "No conversation found to continue"):
            self.assertEqual(show(text)["kind"], "text", text)
        self.assertEqual(show("STATUS working\nRESULT done", "progress"), {"kind": "text"})
        self.assertEqual(show(None), {"kind": "text"})


class Feed(unittest.TestCase):
    def setUp(self):
        saved = core.TEAMDIR, core.EVENTS
        self.addCleanup(lambda: (setattr(core, "TEAMDIR", saved[0]), setattr(core, "EVENTS", saved[1])))
        core.TEAMDIR = Path(tempfile.mkdtemp(prefix="devraid-feed-")); core.EVENTS = core.TEAMDIR / "ev.jsonl"

    def test_cards_keep_their_fields_and_get_display(self):
        core.team_post("alpha", "@suna-dev", "@raid", RESULT, kind="mention")
        core.team_post("alpha", "@root", "all", "▸ $ df -h", kind="progress")
        a, b = crew.feed("alpha")
        self.assertEqual((a["type"], a["text"], a["display"]["kind"]), ("msg", RESULT, "report"))
        self.assertEqual((b["type"], b["display"]), ("progress", {"kind": "text"}))

    def test_screen_junk_replies_are_hidden(self):
        core.team_post("alpha", "Lead", "all", "▝▝   ▝▝   1 awaiting input · 2 completed\n\n  Needs input", kind="reply")
        core.team_post("alpha", "Lead", "all", "Real answer.", kind="reply")
        self.assertEqual([c["text"] for c in crew.feed("alpha")][-1:], ["Real answer."])
        self.assertFalse(any("awaiting input" in c["text"] for c in crew.feed("alpha")))


if __name__ == "__main__":
    unittest.main()
