"""Send now (crew.deliver force=True) and what a phone reads: /api/phone/status, /api/phone/screen, /api/phone/inbox/force.
Real tmux on its own socket; the leader is a screen that never settles."""
import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import sys, time, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401  (own temp home, before raidpoint)
from raidpoint import core, crew, live, phone_status   # noqa: E402
import test_crew, test_phone_api                        # noqa: E402  (their fixtures; unittest runs their tests once, there)

# keeps redrawing (busy) while it reads what is typed, like an agent CLI
BUSY = "cmd:sh -c '(while true; do date +%N; sleep 0.2; done) & stty -icanon; exec cat >/dev/null'"


class ForceSend(unittest.TestCase):
    setUp_crew = test_crew.Crew.setUp

    def setUp(self):
        self.setUp_crew()
        phone_status._SCREENS.clear(); phone_status._ASKED.clear()
        self.conf["crew"]["leader"] = [BUSY]
        crew.set_alias("scm", "demo"); crew.enable("demo")
        crew.wake("demo", "human", "first"); time.sleep(1)

    def screen_text(self):
        return core.pane_text("demo", crew._leader_pane("demo")["id"], 200)

    def test_busy_leader_queues_until_forced(self):
        self.assertEqual(crew.wake("demo", "human", "urgent thing")["delivery"], "leader busy: queued")
        item = crew.inbox("demo", "queued")[0]
        with self.assertRaises(ValueError): crew.force_send("demo", "nope")
        r = crew.force_send("demo", item["id"])
        self.assertEqual((r["sent"], r["result"]), (True, "delivered 1"))
        self.assertIn("urgent thing", self.screen_text())
        self.assertEqual(crew.inbox("demo", "queued"), [])
        with self.assertRaises(ValueError): crew.force_send("demo", item["id"])                    # already sent

    def test_only_one_message_and_chat_force(self):
        a = crew.inbox_add("demo", "human", "alpha msg"); crew.inbox_add("demo", "human", "beta msg")
        crew.force_send("demo", a["id"])
        self.assertEqual([i["text"] for i in crew.inbox("demo", "queued")], ["beta msg"])
        self.assertIn("delivered 2", crew.chat("demo", "gamma msg", force=True))
        self.assertIn("gamma msg", self.screen_text())

    def test_question_blocks_force_and_stop_presses_esc(self):
        crew.inbox_add("demo", "human", "hello")
        with mock.patch.object(live, "state", return_value="question"):
            r = crew.force_send("demo")
            self.assertFalse(r["sent"]); self.assertEqual(len(crew.inbox("demo", "queued")), 1)
            with mock.patch.object(live, "interrupt") as esc:
                self.assertTrue(crew.force_send("demo", stop=True)["sent"])
            esc.assert_called_once_with("demo")

    def test_force_keeps_who_asked_in_the_running_turn(self):
        crew._save_state("demo", {"turn": {"since": 0, "before": "", "relayed": False, "from_suna": True, "askers": ["luna"]}})
        crew.inbox_add("demo", "human", "and also this")
        crew.force_send("demo")
        turn = crew._state("demo")["turn"]
        self.assertEqual((turn["from_suna"], turn["askers"]), (True, ["human", "luna"]))

    def test_phone_status_and_screen(self):
        crew.inbox_add("demo", "human", "use sk-abcdefghijklmnopqrstuvwx now")
        def project(): return phone_status.status()["projects"][0]
        s = project(); lead = s["agents"][0]
        self.assertEqual((s["project"], s["alias"], len(s["agents"])), ("demo", "scm", 1))
        self.assertEqual(sorted(lead), ["model", "name", "queued", "state", "task"])
        self.assertEqual((lead["name"], lead["state"], lead["model"][:4], lead["task"]), ("@scm", "working", "cmd:", None))
        self.assertEqual(sorted(lead["queued"][0]), ["from", "id", "text", "ts"])
        self.assertEqual((lead["queued"][0]["text"], lead["queued"][0]["from"]), ("use «secret» now", "you"))
        self.assertEqual(s["tasks"], {"todo": 0, "doing": 0})
        t = core.task_add("demo", "Fix the login", "human"); core.task_take("demo", crew.LEADER, t["id"])
        s = project()
        self.assertEqual((s["agents"][0]["task"], s["tasks"]["doing"]), ("Fix the login", 1))
        out = phone_status.screen("demo")
        self.assertEqual(sorted(out), ["pane", "text", "ts"]); self.assertEqual(out["pane"], "@scm")
        self.assertIs(phone_status.screen("demo", "@scm"), out)                                    # cached
        with self.assertRaises(ValueError): phone_status.screen("demo", "%999")                    # only crew panes
        other = core.spawn_pane("demo", "shell", "sleep 30")[0]
        with self.assertRaises(ValueError): phone_status.screen("demo", other)
        self.assertEqual(phone_status.project_id("scm"), "demo")
        core.run_tmux("demo", "kill-pane", "-t", crew._leader_pane("demo")["id"])
        self.assertEqual(phone_status.screen("demo")["pane"], None)
        self.assertEqual(project()["agents"][0]["state"], "sleeping")

    def test_screen_rate_limit(self):
        self.assertTrue(phone_status.allow_screen(1)); self.assertFalse(phone_status.allow_screen(1))
        self.assertTrue(phone_status.allow_screen(2))


class PhoneRoutes(unittest.TestCase):
    for _n in ("setUp", "req", "owner", "claim", "paired"): locals()[_n] = getattr(test_phone_api.PhoneApi, _n)

    def test_routes(self):
        for path in ("/api/phone/status", "/api/phone/screen?project=alpha"):
            self.assertEqual(self.req(path)[0], 401, path)
        self.assertEqual(self.req("/api/phone/inbox/force", {"project": "alpha", "id": "x"})[0], 401)
        self.assertEqual(self.owner("/api/phone/status")[0], 401)                                  # the cookie is not a phone
        phone_status._ASKED.clear(); h = self.paired()
        code, r = self.req("/api/phone/status", headers=h)
        self.assertEqual(code, 200); self.assertIn("projects", r)
        self.assertEqual(self.req("/api/phone/screen?project=nope", headers=h)[0], 400)
        self.assertEqual(self.req("/api/phone/screen?project=alpha", headers=h)[0], 429)
        with mock.patch.object(crew, "force_send", return_value={"sent": True, "result": "delivered 1"}) as f:
            code, r = self.req("/api/phone/inbox/force", {"project": "alpha", "id": "ab"}, h)
            self.assertEqual((code, r["sent"]), (200, True)); f.assert_called_once_with("alpha", "ab")
            self.assertEqual(self.req("/api/phone/inbox/force", {"project": "alpha"}, h)[0], 400)
        with mock.patch.object(crew, "chat", return_value="ok") as chat:
            self.req("/api/phone/team", {"project": "alpha", "text": "hi", "force": True}, h)
            self.assertIs(chat.call_args.kwargs["force"], True)
            self.assertEqual(self.req("/api/phone/team", {"project": "alpha", "text": "@root go", "force": True}, h)[0], 403)
            self.assertEqual(self.req("/api/phone/team", {"project": "alpha", "text": "/super root x", "force": True}, h)[0], 403)

    def test_web_force(self):
        self.assertEqual(self.req("/api/inbox/force", {"project": "alpha"})[0], 401)
        self.assertEqual(self.owner("/api/inbox/force", {"project": "alpha"}, raid=False)[0], 403)
        with mock.patch.object(crew, "force_send", return_value={"sent": True, "result": "delivered 1"}) as f:
            self.assertEqual(self.owner("/api/inbox/force", {"project": "alpha", "id": "ab", "stop": True})[0], 200)
        f.assert_called_once_with("alpha", "ab", stop=True)


if __name__ == "__main__":
    unittest.main()
