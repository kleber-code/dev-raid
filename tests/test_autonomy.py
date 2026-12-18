"""Phase 3, autonomy that saves the owner's Claude plan usage (raidpoint/autonomy.py): the check before Luna's heartbeat
round, finish checks, memory reviews, auto-resume after usage limits and quiet runs. Private tmux + temp data (the same
setUp as test_crew); every model is a harmless cmd: link."""
from unittest import mock
import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import json, os, re, shlex, sys, tempfile, time, unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_crew                                    # noqa: E402  (its setUp: private tmux socket, temp data)
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401  (own temp home, before raidpoint)
from raidpoint import autonomy, core, crew          # noqa: E402

NOON = time.mktime(time.strptime("2026-12-09 12:00", "%Y-%m-%d %H:%M"))

def echo(obj): return "cmd:echo " + shlex.quote(json.dumps(obj))       # a cheap "model" that answers this JSON


class FakeLuna:
    def __init__(self, answers=None): self.sent, self.answers = [], list(answers or [])
    def send(self, text, on_delta=None): self.sent.append(text); return self.answers.pop(0) if self.answers else "HEARTBEAT_OK"


class Autonomy(unittest.TestCase):
    setUp = test_crew.Crew.setUp

    def luna(self, answers=None):
        from raidpoint import orchestrator
        f = FakeLuna(answers); old = orchestrator.get_provider
        orchestrator.get_provider = lambda *a, **k: f; self.addCleanup(setattr, orchestrator, "get_provider", old)
        self.conf["crew"].update(master="orchestrator", briefing=False)
        return f

    def home(self):
        h = Path(tempfile.mkdtemp(prefix="devraid-home-")); old = os.environ.get("HOME"); os.environ["HOME"] = str(h)
        self.addCleanup(lambda: os.environ.__setitem__("HOME", old) if old else os.environ.pop("HOME", None))
        return h

    # ------------------------------------------------------------ 5. quiet runs
    def test_quiet_runs_are_logged_not_posted_on_main(self):
        for t in ("HEARTBEAT_OK", "heartbeat_ok.", "ACK", "nothing to do", "Nothing new.", "All checked.\nHEARTBEAT_OK"):
            self.assertTrue(autonomy.is_no_update(t), t)
        for t in ("[scm] DONE: login fixed", "HEARTBEAT_OK\n" + "x" * 400, "ok, but the deploy failed"):
            self.assertFalse(autonomy.is_no_update(t), t)
        self.assertIn("HEARTBEAT_OK", crew.CHANNEL_STYLE); self.assertIn("HEARTBEAT_OK", crew.PATROL_MSG)
        luna = self.luna(["HEARTBEAT_OK", "@scm please look at the tests"]); crew.set_alias("scm", "demo")
        self.assertIn("nothing new", crew.ask_master("HEARTBEAT ROUND", "crew"))          # an automatic round, nothing new
        self.assertFalse(any(m["from"] == crew.MASTER for m in core.team_read(crew.GENERAL)))
        crew.ask_master("HEARTBEAT ROUND", "crew")                                          # something new: posted
        self.assertTrue(any(m["from"] == crew.MASTER for m in core.team_read(crew.GENERAL)))
        self.assertIn("not posted", crew.to_master("demo", "ACK"))                          # a leader's bare ACK to Luna
        self.assertFalse(any(m["text"] == "ACK" for m in core.team_read(crew.GENERAL)))
        st = crew._state("demo"); st["turn"] = {"since": time.time(), "relayed": False, "from_suna": True, "askers": ["luna"]}
        crew._save_state("demo", st); n = len(core.team_read(crew.GENERAL, limit=500))
        crew.relay_reply("demo", "HEARTBEAT_OK")
        self.assertEqual(len(core.team_read(crew.GENERAL, limit=500)), n)                  # not on #main...
        self.assertTrue(any(m["text"] == "HEARTBEAT_OK" for m in core.team_read("demo")))   # ...but logged on its channel
        self.conf["crew"]["quiet_runs"] = False; self.assertFalse(autonomy.is_no_update("HEARTBEAT_OK"))

    # ------------------------------------------------------------ 1. check before wake
    def test_heartbeat_round_only_when_something_is_worth_it(self):
        luna = self.luna(); crew.set_alias("scm", "demo"); self.conf["crew"]["autonomy"] = True
        self.assertTrue(crew.patrol(NOON)); self.assertEqual(len(luna.sent), 1)          # the first round always runs
        self.assertIn("first heartbeat round", autonomy.state()["patrol"]["last_reasons"])
        self.assertEqual(crew.patrol(NOON + 4 * 3600), "")                               # nothing open: no model call
        self.assertEqual(len(luna.sent), 1)
        st = autonomy.state()["patrol"]; self.assertEqual(st["skips"], 1); self.assertIn("nothing", st["last_skip"]["why"])
        self.assertEqual(crew.patrol(NOON + 4 * 3600 + 600), "")                         # rechecked only after 30 min
        core.task_add("demo", "add the invoice export", "human")
        self.assertTrue(crew.patrol(NOON + 4 * 3600 + 31 * 60)); self.assertEqual(len(luna.sent), 2)
        self.assertTrue(any("open tasks" in r for r in autonomy.state()["patrol"]["last_reasons"]))
        # a per-project script can veto (the task is still open)
        sc = self.tmp / "check.sh"; sc.write_text('#!/bin/sh\necho \'{"wake": false}\'\n'); sc.chmod(0o755)
        self.conf["crew"]["patrol_check"] = str(sc)
        self.assertEqual(autonomy.wake_reasons(NOON + 9 * 3600, NOON + 8 * 3600), [])
        sc.write_text('#!/bin/sh\necho "{\\"wake\\": true, \\"reason\\": \\"$1 has new sales\\"}"\n')
        self.assertIn("@scm: demo has new sales", autonomy.wake_reasons(NOON + 9 * 3600, NOON + 8 * 3600))
        del self.conf["crew"]["patrol_check"]
        # the other reasons
        core.task_finish("demo", core.task_list("demo")[0]["id"], "human", "done")
        last = NOON + 8 * 3600
        self.assertEqual([r for r in autonomy.wake_reasons(last + 60, last) if "review" not in r], [])
        crew.inbox_add("demo", "human", "hello"); self.assertIn("@scm: 1 queued messages", autonomy.wake_reasons(last + 60, last))
        crew._mark("demo", {i["id"] for i in crew.inbox("demo")}, "delivered")
        hf = crew.handover_file("demo"); hf.parent.mkdir(parents=True, exist_ok=True)
        hf.write_text("Goal: x\nState: y\nNext: -\n"); self.assertFalse(any("HANDOVER" in r for r in autonomy.wake_reasons(last + 60, last)))
        hf.write_text("Goal: x\nState: y\nNext:\n- wire the export button\n")
        self.assertTrue(any("HANDOVER Next" in r for r in autonomy.wake_reasons(last + 60, last)))
        hf.unlink()
        core.team_post(crew.DEPLOY, "satela", "all", "shop ✗ FAILED abc123", kind="deploy")
        self.assertIn("a deploy failed", autonomy.wake_reasons(time.time() + 60, time.time() - 60))
        old = autonomy._ci_failed; autonomy._ci_failed = lambda p, d: True; self.addCleanup(setattr, autonomy, "_ci_failed", old)
        self.assertIn("@scm: CI failed", autonomy.wake_reasons(time.time() + 60, time.time() + 30))
        autonomy._ci_failed = old
        self.assertTrue(any("no round for 25h" in r for r in autonomy.wake_reasons(last + 25 * 3600, last)))
        self.conf["crew"]["patrol_precheck"] = False; self.assertEqual(autonomy.before_patrol(last + 60, 3), "")

    # ------------------------------------------------------------ 2. finish check
    def test_finish_check_bounces_a_worker_result_once(self):
        crew.set_alias("scm", "demo"); crew.enable("demo")
        self.conf["crew"]["cheap"] = [echo({"done": False, "missing": "the tests for the export"})]
        w = crew.spawn_worker("demo", "add the CSV export with tests", "csv", by="Lead"); time.sleep(0.4)
        crew.finish_worker("demo", w["name"], "completed", "DONE: export added")
        q = autonomy.state()["finish_queue"]; self.assertEqual(len(q), 1)
        self.assertEqual(q[0]["task"], "add the CSV export with tests"); self.assertTrue(q[0]["diffstat"])
        did = autonomy.tick(); self.assertTrue(any("bounced" in d for d in did), did)
        msg = [i for i in crew.inbox("demo") if i["from"] == "finish-check"]
        self.assertEqual(len(msg), 1); self.assertIn("finish check: missing the tests for the export", msg[0]["text"])
        autonomy.queue_finish_check("demo", {"worker": "w-csv2", "task": "add the CSV export  with tests", "summary": "DONE"}, diffstat="")
        self.assertTrue(any(d.endswith(": cap") for d in autonomy.tick()))                # 1 bounce per task (finish_check_bounces)
        self.assertEqual(len([i for i in crew.inbox("demo") if i["from"] == "finish-check"]), 1)
        self.conf["crew"]["cheap"] = [echo({"done": True})]
        autonomy.queue_finish_check("demo", {"worker": "w-x", "task": "rename the button", "summary": "DONE"}, diffstat="")
        self.assertTrue(any(d.endswith(": done") for d in autonomy.tick()))
        self.conf["crew"]["cheap"] = ["cmd:sh -c 'echo I think it is fine' --"]                       # no JSON: never bounce on doubt
        autonomy.queue_finish_check("demo", {"worker": "w-y", "task": "rename the link", "summary": "DONE"}, diffstat="")
        self.assertTrue(any(d.endswith(": unknown") for d in autonomy.tick()))
        self.conf["crew"]["cheap"] = ["claude:sonnet"]                                    # a real model: refused under tests
        self.assertIsNone(autonomy.ask_cheap("hi")[0])
        crew.finish_worker("demo", "nobody", "failed"); self.conf["crew"]["finish_check"] = False
        autonomy.queue_finish_check("demo", {"worker": "w", "task": "something else", "summary": ""}, diffstat="")
        self.assertEqual(autonomy.state()["finish_queue"], [])

    def test_finish_check_after_a_leader_says_done(self):
        crew.set_alias("scm", "demo")
        self.conf["crew"]["cheap"] = [echo({"done": True})]
        since = time.time(); it = crew.inbox_add("demo", "human", "please add the login page with its tests")
        crew._mark("demo", {it["id"]}, "delivered")
        st = crew._state("demo"); st["turn"] = {"since": since, "relayed": False, "askers": ["human"]}; crew._save_state("demo", st)
        crew.relay_reply("demo", "RESULT done\nDID: login page + tests\nREF: main")
        q = autonomy.state()["finish_queue"]; self.assertEqual(len(q), 1)
        self.assertEqual(q[0]["who"], crew.LEADER); self.assertIn("login page", q[0]["task"])
        self.assertTrue(any(d.endswith(": done") for d in autonomy.tick()))
        st = crew._state("demo"); st["turn"] = {"since": time.time(), "relayed": False}; crew._save_state("demo", st)
        crew.relay_reply("demo", "STATUS working\nDID: reading the code")                 # not a DONE: no check
        self.assertEqual(autonomy.state()["finish_queue"], [])

    # ------------------------------------------------------------ 3. memory review
    def test_memory_review_on_sleep_and_every_n_turns(self):
        h = self.home(); crew.set_alias("scm", "demo")
        key = re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(self.dir)); td = h / ".claude" / "projects" / key; td.mkdir(parents=True)
        lines = [{"type": "user", "message": {"content": "why do totals look wrong in the invoice?"}},
                 {"type": "assistant", "message": {"content": [{"type": "text", "text": "Money fields are integer cents; the "
                  "view divided twice. Fixed in invoice.py and added a test." + " detail" * 40}, {"type": "tool_use", "name": "x"}]}}]
        tr = td / "s1.jsonl"; tr.write_text("\n".join(json.dumps(l) for l in lines) + "\n")
        self.assertEqual(autonomy.newest_transcript("demo"), tr)
        self.assertIn("integer cents", autonomy.transcript_tail(tr)); self.assertNotIn("tool_use", autonomy.transcript_tail(tr))
        core.mem_add("demo", "Deploys go through Satela only", "decision")
        ans = {"memories": ["Money fields are integer cents (never divide twice)", "money fields are integer cents (never divide twice)",
                            "Deploys go through Satela only", "ok"], "handover": "Goal: invoices\nState: totals fixed\nNext: -"}
        self.conf["crew"].update(cheap=[echo(ans)], memory_review_turns=2)
        crew.enable("demo"); crew.ensure_leader("demo"); time.sleep(0.5)
        for _ in range(5):                                                                   # idle: put to sleep -> queued
            if crew.sleep_if_idle("demo", idle_s=0): break
            time.sleep(0.2)
        self.assertIsNone(crew._leader_pane("demo"))
        self.assertEqual([i["project"] for i in autonomy.state()["memory_queue"]], ["demo"])
        did = autonomy.tick(); self.assertTrue(any("1 memories, HANDOVER refreshed" in d for d in did), did)
        texts = [m["text"] for m in core.mem_recent("demo", 20)]
        self.assertEqual(sum("integer cents" in t for t in texts), 1); self.assertEqual(sum("Satela" in t for t in texts), 1)
        self.assertIn("totals fixed", crew.handover_file("demo").read_text())
        for _ in range(2):                                                                   # every 2 turns: queued again
            st = crew._state("demo"); st["turn"] = {"since": time.time(), "relayed": False}; crew._save_state("demo", st)
            crew.relay_reply("demo", "STATUS working")
        self.assertEqual(len(autonomy.state()["memory_queue"]), 1)
        self.assertTrue(any("already reviewed" in d for d in autonomy.tick()))               # same transcript: no model call
        crew.handover_file("demo").write_text("Goal: mine\n"); os.utime(tr, None)
        with open(tr, "a") as f: f.write(json.dumps(lines[1]) + "\n")
        autonomy.queue_memory_review("demo"); autonomy.tick()
        self.assertEqual(crew.handover_file("demo").read_text(), "Goal: mine\n")            # fresh HANDOVER is left alone

    def test_memory_review_never_shrinks_the_handover(self):
        bad = autonomy._handover_problem
        self.assertEqual(bad("", "Goal: x\nNext: y."), "")
        self.assertEqual(bad("", "Goal: x."), "no Next")
        big = "\n".join(f"- line {i}." for i in range(20)) + "\nNext: ship."
        self.assertEqual(bad(big, "Goal: one task.\nNext: -"), "lost most of the lines")       # the 17-line stub case
        self.assertEqual(bad(big, big.replace("line 3", "line three")), "")
        self.assertIn("{handover}", autonomy.MEMORY_PROMPT); self.assertIn("NEVER drop", autonomy.MEMORY_PROMPT)

    def test_a_cut_or_partial_handover_is_refused(self):
        bad = autonomy._handover_problem
        old = "<!-- refreshed -->\n# x HANDOVER\nGOAL\nShip.\n## State\nLive.\nOpen: none\nRULES (ours)\n- one.\nNext: -"
        self.assertEqual(bad(old, old), "")
        self.assertEqual(bad(old, "  \n<!-- only a comment -->"), "empty")
        self.assertEqual(bad("", "\n".join(["Next: a."] * 41)), "longer than 40 lines")
        self.assertIn("characters", bad("", "Next: " + "x" * crew.HANDOVER_MAX + "."))
        self.assertEqual(bad(old, old + "\n- after a ~10 "), "ends mid-sentence")
        self.assertEqual(bad(old, old + "\nState:"), "ends mid-sentence")
        self.assertEqual(bad(old, old.replace("RULES (ours)\n- one.\nNext: -", "Ask next week.")), "lost section next, rules")
        for end in ("Next: none", "Next: wait (PR #3)", "**Next:** ship it.**"):
            self.assertEqual(bad("", end), "", end)

    def test_a_refused_handover_keeps_the_old_one_and_is_logged(self):
        h = self.home()
        key = re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(self.dir)); td = h / ".claude" / "projects" / key; td.mkdir(parents=True)
        tr = td / "s1.jsonl"; tr.write_text(json.dumps({"type": "user", "message": {"content": "fix the totals " * 40}}) + "\n")
        hf = crew.handover_file("demo"); hf.parent.mkdir(parents=True, exist_ok=True)
        old = "Goal: invoices.\n" + "".join(f"- fact {i} {'x' * 200}.\n" for i in range(25)) + "Rules: keep.\nNext: ship.\n"
        hf.write_text(old); os.utime(hf, (1, 1))
        self.conf["crew"].update(cheap=[echo({"memories": [], "handover": "Goal: invoices.\nNext: after a ~10"})])
        with mock.patch.object(core, "log_event") as log:
            self.assertEqual(autonomy.run_memory_review("demo"), "0 memories")
        self.assertEqual(hf.read_text(), old)
        self.assertIn("HandoverRefused", [c.args[0]["event"] for c in log.call_args_list])
        tr.write_text(tr.read_text() * 2)                                                  # a good one, over 4000: kept whole
        self.conf["crew"].update(cheap=[echo({"memories": [], "handover": old})])
        self.assertIn("HANDOVER refreshed", autonomy.run_memory_review("demo"))
        self.assertTrue(hf.read_text().endswith(old))

    # ------------------------------------------------------------ 4. auto-resume after usage limits
    def test_parse_reset_times(self):
        from zoneinfo import ZoneInfo
        now = NOON
        ts, m = autonomy.parse_reset("5-hour limit reached ∙ resets 8pm (America/Sao_Paulo)", now)
        sp = datetime.fromtimestamp(now, ZoneInfo("America/Sao_Paulo"))
        exp = sp.replace(hour=20, minute=0, second=0, microsecond=0)
        if exp.timestamp() <= now: exp += timedelta(days=1)
        self.assertEqual(ts, exp.timestamp()); self.assertIn("resets 8pm", m)
        ts, _ = autonomy.parse_reset("You've hit your limit · resets at 15:00", now)
        self.assertEqual(ts, datetime.fromtimestamp(now).replace(hour=15, minute=0, second=0, microsecond=0).timestamp())
        ts, _ = autonomy.parse_reset("You've hit your limit · resets at 09:30", now)        # already past today: tomorrow
        self.assertGreater(ts, now); self.assertLess(ts - now, 86400)
        self.assertEqual(autonomy.parse_reset("Usage limit reached, resets in 2h 30m", now)[0], now + 9000)
        self.assertEqual(autonomy.parse_reset("Individual quota reached. Please upgrade your subscription to increase your\n  limits. "
                                              "Resets in 4h46m28s.", now)[0], now + 4 * 3600 + 46 * 60)
        agy = "⚠ You've reached your Google AI Pro quota limit. Resets tomorrow at 2:04 AM.\nUpgrade to AI Ultra:\nhttps://x\nError ID: 1\n>\n? for shortcuts"
        self.assertTrue(crew.SCREEN_LIMIT_RE.search(agy))
        ts, _ = autonomy.parse_reset(agy, now); self.assertEqual(time.localtime(ts)[3:5], (2, 4)); self.assertTrue(now < ts <= now + 86400)
        self.assertEqual(autonomy.parse_reset("Claude AI usage limit reached|%d" % (now + 600), now)[0], now + 600)
        ts, _ = autonomy.parse_reset("You've hit your weekly limit · resets Mon 12:00am", now)
        self.assertEqual(datetime.fromtimestamp(ts).weekday(), 0); self.assertLess(ts - now, 8 * 86400)
        ts, _ = autonomy.parse_reset("Opus weekly limit reached ∙ resets Dec 12, 1pm", now)
        self.assertEqual(datetime.fromtimestamp(ts).strftime("%m-%d %H"), "12-12 13")
        for t in ("usage limit reached, try later", "resets 8pm", "limit reached ∙ resets 3", "limit reached ∙ resets 8pm (Etc/Nowhere)"):
            self.assertIsNone(autonomy.parse_reset(t, now), t)

    def test_auto_resume_after_the_limit_resets(self):
        crew.set_alias("scm", "demo"); crew.enable("demo"); crew.ensure_leader("demo"); time.sleep(0.5)
        pn = crew._leader_pane("demo")
        core.type_into("demo", pn["id"], "You've hit your limit · resets in 1h"); time.sleep(0.5)
        t0 = time.time(); did = crew.supervise("demo")
        self.assertTrue(any("cmd locked" in d for d in did), did)
        self.assertAlmostEqual(crew.locks()["cmd"]["until"], t0 + 3600 + 120, delta=15)    # reset + 2 min, not DEFAULT_LOCK_S
        self.assertIsNotNone(crew._leader_pane("demo"))                                    # no other model: it stays, waiting
        e = autonomy.state()["resume"]["demo/Lead"]; self.assertEqual(e["link"], "cmd:cat")
        crew.supervise("demo")                                                              # the same banner never re-arms it later
        self.assertEqual(autonomy.state()["resume"]["demo/Lead"]["at"], e["at"])
        self.assertEqual(autonomy.resume_tick(), [])                                        # not due yet
        self.assertEqual(autonomy.resume_tick(e["at"] - 1), [])                             # still locked: waits
        crew.unlock("cmd")                                                                  # the lock expired (survives restarts: on disk)
        self.assertEqual(autonomy.resume_tick(e["at"] + 1), ["demo/Lead: continue sent"]); time.sleep(0.4)
        self.assertIn("continue", core.pane_text("demo", pn["id"]))
        self.assertEqual(autonomy.state()["resume"]["demo/Lead"]["tries"], 1)
        for i in range(8): core.type_into("demo", pn["id"], f"working on step {i}")         # the banner scrolled away
        time.sleep(0.5)
        self.assertEqual(autonomy.resume_tick(time.time() + 3600 * 3), ["demo/Lead: resumed"])
        self.assertNotIn("demo/Lead", autonomy.state().get("resume", {}))
        self.assertTrue(any("resumed after the usage limit" in m["text"] for m in core.team_read("demo")))
        # a leader that is now on another model is not "continued"
        autonomy.on_limit("demo", {"name": "Lead", "link": "cmd:other", "pane": pn["id"]}, "limit reached ∙ resets in 1h")
        self.assertEqual(autonomy.resume_tick(time.time() + 7200), ["demo/Lead: now on cmd:cat"])
        self.conf["crew"]["auto_resume"] = False
        self.assertIsNone(autonomy.on_limit("demo", {"name": "Lead", "link": "cmd:cat"}, "limit reached ∙ resets in 1h"))


if __name__ == "__main__":
    unittest.main()
