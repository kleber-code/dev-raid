"""The live view of a leader (raidpoint/live.py): its Claude Code transcript -> typed events, read incrementally from a
byte offset, robust to a partial last line and to huge files. Fixtures in tests/fixtures/live/."""
import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import base64, json, os, re, sys, tempfile, time, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401  (own temp home, before raidpoint)
from raidpoint import core, live   # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "live"


class Live(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="devraid-live-"))
        saved = {k: getattr(core, k) for k in ("PROJ", "CFG", "DATA")}
        self.addCleanup(lambda: [setattr(core, k, v) for k, v in saved.items()])
        core.PROJ = self.tmp / "projects.json"; core.CFG = self.tmp; core.DATA = self.tmp
        old = os.environ.get("CLAUDE_CONFIG_DIR")
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.tmp / "claude")
        self.addCleanup(lambda: os.environ.__setitem__("CLAUDE_CONFIG_DIR", old) if old else os.environ.pop("CLAUDE_CONFIG_DIR", None))
        self.dir = self.tmp / "my proj.x"; self.dir.mkdir()
        core.update_projects(lambda db: db.__setitem__("alpha", {"dir": str(self.dir)}))
        live._STATE.clear()

    def put(self, fixture, name="s1.jsonl", mtime=None):
        d = self.tmp / "claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(self.dir))
        d.mkdir(parents=True, exist_ok=True)
        f = d / name
        f.write_text((FIX / fixture).read_text().replace("/PROJECT", os.path.realpath(self.dir)))
        if mtime: os.utime(f, (mtime, mtime))
        return f

    def test_no_transcript(self):
        r = live.events("alpha")
        self.assertEqual((r["events"], r["transcript"], r["state"], r["working"]), ([], None, "none", False))
        self.assertEqual(live.state("alpha"), "none")

    def test_events_from_a_transcript(self):
        self.put("working.jsonl")
        r = live.events("alpha")
        ev = r["events"]; kinds = [e["kind"] for e in ev]
        self.assertTrue(r["reset"]); self.assertEqual(r["transcript"], "s1.jsonl")
        texts = " ".join(e["text"] for e in ev)
        for noise in ("system-reminder", "secret plan", "a subagent talking", "/clear", "Caveat", "briefing"):
            self.assertNotIn(noise, texts)                                   # reminders, thinking, sidechains, hooks: skipped
        self.assertEqual(ev[0], {**ev[0], "kind": "user", "text": "Messages for you: - from human: fix the login bug"})
        self.assertEqual(ev[1]["kind"], "text"); self.assertIn("```py", ev[1]["text"])
        read = next(e for e in ev if e["tool"] == "Read")
        self.assertEqual(read["summary"], "Read app/login.py")               # relative to the project
        res = next(e for e in ev if e["kind"] == "tool_result" and e["ref"] == read["ref"])
        self.assertEqual(res["text"].count("\n"), live.RESULT_LINES - 1)     # first lines only...
        self.assertIn("8\tend", res["detail"]); self.assertEqual(res["summary"], "8 lines")   # ...the rest on expand
        diff = next(e for e in ev if e["kind"] == "diff")
        self.assertEqual((diff["tool"], diff["summary"]), ("Edit", "Edit app/login.py  +2 −0"))
        self.assertIn("     return check(user)", diff["detail"]); self.assertIn("+    if not user:", diff["detail"])
        bash = next(e for e in ev if e["tool"] == "Bash")
        self.assertEqual(bash["summary"], "$ pytest -q tests/test_login.py"); self.assertIn("# run the login tests", bash["detail"])
        err = next(e for e in ev if e["kind"] == "tool_result" and e["ref"] == bash["ref"])
        self.assertFalse(err["ok"]); self.assertIn("FAILED", err["text"])
        self.assertIn("[interrupted]", [e["text"] for e in ev if e["kind"] == "user"])
        grep = next(e for e in ev if e["tool"] == "Grep")
        self.assertTrue(grep["summary"].startswith("Grep def check  in app"))
        mcp = next(e for e in ev if e["tool"].startswith("mcp__"))
        self.assertTrue(mcp["summary"].startswith("team_post(to=human")); self.assertEqual(kinds[-1], "tool")
        self.assertEqual(len({e["id"] for e in ev}), len(ev))               # ids are unique (byte offset : block)
        self.assertGreater(ev[0]["ts"], 1.7e9)
        self.assertEqual((r["state"], r["working"]), ("working", True))     # a Bash is running
        self.assertEqual(live.events("alpha", limit=3)["events"], ev[-3:])

    def test_incremental_and_partial_lines(self):
        f = self.put("done.jsonl")
        r = live.events("alpha"); n = len(r["events"]); off = r["offset"]
        self.assertEqual(off, f.stat().st_size)
        again = live.events("alpha", off, transcript=r["transcript"])
        self.assertEqual((again["events"], again["offset"], again["reset"]), ([], off, False))
        line = json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "more"}]},
                           "timestamp": "2026-12-09T11:01:00.000Z"})
        with open(f, "a") as w: w.write(line[:20])                            # the CLI is in the middle of a line
        part = live.events("alpha", off)
        self.assertEqual((part["events"], part["offset"]), ([], off))         # left for the next call
        with open(f, "a") as w: w.write(line[20:] + "\n")
        full = live.events("alpha", off)
        self.assertEqual([e["text"] for e in full["events"]], ["more"]); self.assertEqual(full["offset"], f.stat().st_size)
        self.assertEqual(len(live.events("alpha")["events"]), n + 1)
        self.assertTrue(live.events("alpha", 10 ** 9)["reset"])               # an offset past the end: start again
        g = self.put("working.jsonl", "s2.jsonl", mtime=time.time() + 5)     # a newer conversation
        moved = live.events("alpha", full["offset"], transcript="s1.jsonl")
        self.assertTrue(moved["reset"]); self.assertEqual(moved["transcript"], g.name)

    def test_states(self):
        f = self.put("done.jsonl")
        self.assertEqual(live.state_of(f), "waiting")                        # its turn ended asking you something
        r = live.events("alpha")
        w = next(e for e in r["events"] if e["kind"] == "diff")
        self.assertEqual(w["summary"], "Write NOTES.md  +2"); self.assertIn("+# Notes", w["detail"])
        txt = f.read_text().replace("ASK: should I open a PR?", "ASK: none").replace("NEED-DECISION", "DONE")
        f.write_text(txt); self.assertEqual(live.state_of(f), "idle")
        q = {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "tool_use", "id": "toolu_q", "name": "AskUserQuestion",
             "input": {"questions": [{"question": "Which database?", "options": [{"label": "sqlite", "description": "simple"}]}]}}],
             "stop_reason": "tool_use"}, "timestamp": "2026-12-09T11:02:00.000Z"}
        with open(f, "a") as w: w.write(json.dumps(q) + "\n")
        self.assertEqual(live.state_of(f), "question")                       # waits for you: red
        ev = live.events("alpha")["events"][-1]
        self.assertEqual((ev["kind"], ev["text"]), ("question", "Which database?")); self.assertIn("sqlite", ev["detail"])
        g = self.put("working.jsonl", "old.jsonl", mtime=time.time() - 7200)
        self.assertEqual(live.state_of(g), "idle")                           # a stale file: the CLI is gone

    def test_huge_file_reads_only_the_tail(self):
        f = self.put("done.jsonl")
        big = json.dumps({"type": "user", "message": {"role": "user", "content": "x" * (live.TAIL_BYTES + 1000)}}) + "\n"
        f.write_text(big + f.read_text())
        r = live.events("alpha")
        self.assertEqual(r["events"][0]["text"], "write the notes file")      # the huge first line is cut off, not parsed
        self.assertEqual(r["offset"], f.stat().st_size)
        old = live.CHUNK_BYTES; live.CHUNK_BYTES = 4096; self.addCleanup(setattr, live, "CHUNK_BYTES", old)
        f.write_text(big + (FIX / "done.jsonl").read_text())
        r = live.events("alpha", 1)                                           # inside a line bigger than a chunk: skip it
        self.assertEqual(r["offset"], len(big.encode()))
        self.assertEqual(live.events("alpha", r["offset"])["events"][0]["text"], "write the notes file")

    def test_tool_summaries(self):
        k, s, d = live.tool_event("MultiEdit", {"file_path": "/x/a.py", "edits": [{"old_string": "a", "new_string": "b"},
                                                                                   {"old_string": "c", "new_string": "d\ne"}]}, "/x")
        self.assertEqual((k, s), ("diff", "Edit a.py  +3 −2"))
        self.assertEqual(live.tool_event("Task", {"description": "review", "subagent_type": "Explore", "prompt": "p"})[1], "Agent Explore: review")
        self.assertEqual(live.tool_event("WebSearch", {"query": "svelte 5"})[1], "Search the web: svelte 5")
        k, s, d = live.tool_event("TodoWrite", {"todos": [{"content": "a", "status": "completed"}, {"content": "b", "status": "pending"}]})
        self.assertEqual(s, "Todo list  1/2 done"); self.assertEqual(d, "[x] a\n[ ] b")
        self.assertEqual(live.tool_event("Glob", {"pattern": "**/*.py"})[1], "Glob **/*.py")
        self.assertTrue(live.tool_event("Weird", {"a": 1})[1].startswith("Weird {"))
        diff, a, r = live.unified("\n".join(map(str, range(2000))), "", "big")
        self.assertLessEqual(diff.count("\n"), live.MAX_DIFF_LINES + 1); self.assertEqual(r, 2000)

    def test_a_picture_the_agent_opened(self):
        png = b"\x89PNG\r\n\x1a\nabc"; f = self.put("working.jsonl"); pos = f.stat().st_size
        src = lambda kind: {"type": "image", "source": {"type": "base64", "media_type": kind, "data": base64.b64encode(png).decode()}}
        with open(f, "a") as h:
            h.write(json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t9",
                                "content": [src("image/svg+xml"), src("image/png")]}]}}) + "\n")
        e = next(x for x in live.events("alpha")["events"] if x.get("images"))
        self.assertEqual((e["id"], e["images"], e["text"]), (f"{pos}:0", 1, ""))
        self.assertEqual(live.image("alpha", "s1.jsonl", e["id"], "0"), ("image/png", png))
        for tr, eid, n in (("s1.jsonl", e["id"], 1), ("s1.jsonl", e["id"], -1), ("s1.jsonl", "0:0", 0), ("s1.jsonl", f"{pos + 3}:0", 0),
                           ("../s1.jsonl", e["id"], 0), ("nope.jsonl", e["id"], 0), ("s1.jsonl", "x", 0), (None, None, "y")):
            with self.assertRaises(LookupError, msg=(tr, eid, n)): live.image("alpha", tr, eid, n)


if __name__ == "__main__":
    unittest.main()
