"""Finished-task events, the signed webhook and the callbacks of tasks and workers (docs/notify.md)."""
import hashlib, hmac, json, os, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401  (own temp home, before raidpoint)
from raidpoint import core, crew, hub, notify, tools


def patch(case, obj, name, value):
    p = mock.patch.object(obj, name, value); p.start(); case.addCleanup(p.stop)


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        patch(self, notify, "_file", lambda: self.d / "notify.jsonl")
        patch(self, core, "TASKDIR", self.d); patch(self, core, "TEAMDIR", self.d)
        patch(self, core, "load_projects", lambda: {"demo": {"alias": "dm", "dir": str(self.d)},
                                                    "other": {"alias": "ot", "dir": str(self.d)}})
        patch(self, core, "list_panes", lambda p: [])
        self.woke, self.master = [], []
        patch(self, crew, "wake", lambda p, frm, text, to=None: self.woke.append((p, frm, text)))
        patch(self, crew, "to_master", lambda p, text, **k: self.master.append((p, text, k)))

    def events(self): return notify.events()["events"]
    def team(self, to): return [m for m in core.team_read("demo") if m["to"] == to]


class Events(Base):
    def test_done_and_blocked_of_kleber_or_luna(self):
        a = core.task_add("demo", "ship it", core.HUMAN); b = core.task_add("demo", "fix it", "luna")
        core.task_finish("demo", a["id"], "Lead", "done", "See http://x.io then https://github.com/o/r/pull/9. And https://b.io")
        core.task_finish("demo", b["id"], "Lead", "blocked", "no key")
        got = [(e["kind"], e["priority"], e["title"], e["link"]) for e in self.events()]
        self.assertEqual(got, [("task_done", "normal", "[dm] ship it", "https://github.com/o/r/pull/9"),
                               ("task_blocked", "urgent", "[dm] fix it", "")])
        self.assertEqual(self.events()[1]["body"], "no key")

    def test_no_event_for_other_creators_repeats_or_todo(self):
        a = core.task_add("demo", "a leader's task", "Lead"); b = core.task_add("demo", "b", core.HUMAN)
        core.task_finish("demo", a["id"], "Lead", "done")
        core.task_finish("demo", b["id"], "Lead", "todo")
        self.assertEqual(self.events(), [])
        core.task_finish("demo", b["id"], "Lead", "done"); core.task_finish("demo", b["id"], "Lead", "done")
        self.assertEqual(len(self.events()), 1)

    def test_a_failing_emit_never_breaks_finish(self):
        a = core.task_add("demo", "a", core.HUMAN, on_done="@ot")
        with mock.patch.object(notify, "emit", side_effect=RuntimeError("disk")), \
             mock.patch.object(crew, "wake", side_effect=RuntimeError("tmux")):
            self.assertEqual(core.task_finish("demo", a["id"], "Lead", "done")["status"], "done")

    def test_done_report_to_kleber(self):
        core.team_post("demo", "Lead", core.HUMAN, "[dm] DONE: new page\nhttps://a.io/1\nhttps://a.io/2")
        self.assertEqual([(e["kind"], e["priority"], e["link"]) for e in self.events()], [("done", "normal", "https://a.io/1")])


class Callbacks(Base):
    def test_each_target_gets_one_message(self):
        t = core.task_add("demo", "ship", "Lead", on_done="@ot, luna, human, helper, @OT")
        self.assertEqual(t["on_done"], ["@ot", "luna", core.HUMAN, "helper"])
        self.assertEqual(self.woke, [])
        core.task_finish("demo", t["id"], "Lead", "done", "ok https://a.io/r")
        text = f"Task {t['id']} done in #demo: ship\nok https://a.io/r"
        self.assertEqual(self.woke, [("other", "@dm", text)])
        self.assertEqual([(p, x) for p, x, _ in self.master], [("demo", text)])
        self.assertTrue(self.master[0][2]["force"])
        self.assertEqual([m["text"] for m in self.team(core.HUMAN)], [text])       # not also the standard message
        self.assertEqual([m["text"] for m in self.team("helper")], [text])

    def test_link_is_added_when_the_text_does_not_end_with_it(self):
        t = core.task_add("demo", "ship", on_done=["@ot"])
        core.task_finish("demo", t["id"], "Lead", "done", "https://a.io/r is live")
        self.assertTrue(self.woke[0][2].endswith("is live\nhttps://a.io/r"))

    def test_a_leader_does_not_wake_itself(self):
        t = core.task_add("demo", "x", on_done="@dm")
        core.task_finish("demo", t["id"], "Lead", "done"); self.assertEqual(self.woke, [])
        u = core.task_add("demo", "y", on_done="Lead")
        core.task_finish("demo", u["id"], "task-1", "done"); self.assertEqual([w[0] for w in self.woke], ["demo"])

    def test_watch_adds_dedups_and_caps(self):
        t = core.task_add("demo", "x")
        a = {"project": "demo", "id": t["id"]}
        with mock.patch.object(core, "whoami", lambda p=None: "luna"):
            tools.t_task_watch({**a, "notify": "@ot, luna"})
            self.assertEqual(tools.t_task_watch({**a, "notify": "@suna, @other, a1"})["on_done"], ["@ot", "luna", "a1"])
            self.assertEqual(tools.t_task_list({"project": "demo"})[0]["on_done"], ["@ot", "luna", "a1"])
            for bad in ("a2, a3, a4", "@nobody", ""):
                with self.assertRaises(ValueError): tools.t_task_watch({**a, "notify": bad})
        with mock.patch.object(core, "whoami", lambda p=None: "w-one"):
            with self.assertRaises(ValueError): tools.t_task_watch({**a, "notify": "human"})
            with self.assertRaises(ValueError): tools.t_task_add({"project": "demo", "title": "t", "on_done": "@ot"})
        self.assertIn("task_watch", hub.HUB_TOOLS)

    def test_a_card_moved_by_kleber_calls_back_without_an_event(self):
        t = core.task_add("demo", "x", core.HUMAN, on_done="@ot")
        core.task_move("demo", t["id"], "done"); core.task_move("demo", t["id"], "done")
        self.assertEqual(len(self.woke), 1); self.assertEqual(self.events(), [])

    def test_worker_report(self):
        patch(self, core, "alive", lambda: set()); patch(self, crew, "_deliver_results", lambda p: None)
        patch(self, crew, "_auto", lambda *a, **k: None)
        crew._set("demo", "w-1", {"role": "worker", "task": "look", "by": "Lead", "notify_to": ["@ot"]})
        crew.finish_worker("demo", "w-1", "completed", "found it", report={"status": "done", "result": "found it",
                                                                           "evidence": ["https://a.io/e"]})
        self.assertEqual(self.woke, [("other", "@dm", "Worker report (done) in #demo: look\nfound it\nhttps://a.io/e")])
        self.assertIsNone(crew.finish_worker("demo", "w-1", "completed"))
        self.assertEqual(len(self.woke), 1); self.assertEqual(self.events(), [])

    def test_spawn_worker_checks_notify_to_first(self):
        with self.assertRaises(ValueError): crew.spawn_worker("demo", "t", notify_to="@nobody")


class Webhook(Base):
    def setUp(self):
        super().setUp()
        got = self.got = []
        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_POST(h):
                got.append((h.headers["X-Devraid-Signature"], h.rfile.read(int(h.headers["Content-Length"]))))
                h.send_response(500 if h.path == "/fail" else 200); h.send_header("Content-Length", "0"); h.end_headers()
        srv = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close); self.addCleanup(srv.shutdown)
        self.url = f"http://127.0.0.1:{srv.server_port}"
        patch(self, hub, "token", lambda: "tok"); patch(self, notify, "WEBHOOK_PAUSE", 0)

    def emit(self, url):
        with mock.patch.object(core, "load_config", lambda: {"notify": {"webhook_url": url}}):
            ev = notify.emit("done", "normal", "demo", "olá")
        for t in threading.enumerate():
            if t.name == "notify-webhook": t.join(10)
        return ev

    def test_signed_post(self):
        ev = self.emit(self.url + "/ok")
        (sig, body), = self.got
        self.assertEqual(json.loads(body), ev)
        self.assertEqual(sig, "sha256=" + hmac.new(b"tok", body, hashlib.sha256).hexdigest())

    def test_two_retries(self):
        self.emit(self.url + "/fail"); self.assertEqual(len(self.got), 3)

    def test_off_without_url_scheme_or_token(self):
        for url in ("", "file:///etc/passwd"): self.assertIsNotNone(self.emit(url))
        with mock.patch.object(hub, "token", lambda: ""): self.emit(self.url)
        self.assertEqual(self.got, [])


if __name__ == "__main__":
    unittest.main()
