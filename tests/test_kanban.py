"""The crew's Kanban (raidpoint/kanban.py): columns, the 7-day cut of Done, links, flow counts, Kleber-only moves,
and the web API. Everything in a temporary data folder with a private tmux."""
import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import json, os, shutil, sys, tempfile, threading, time, unittest, urllib.error, urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401  (own temp home, before raidpoint)
from raidpoint import core, crew, kanban, palette, profiles, web   # noqa: E402

NOW = time.time()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="devraid-kanban-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        names = ("TMUX", "PROJ", "CFG", "DATA", "TEAMDIR", "TASKDIR", "LIVE", "EVENTS", "REQDIR")
        saved = {k: getattr(core, k) for k in names}
        self.addCleanup(lambda: [setattr(core, k, v) for k, v in saved.items()])
        core.TMUX = ["tmux", "-L", f"devraid-test-kanban-{os.getpid()}", "-f", "/dev/null"]
        core.PROJ = self.tmp / "projects.json"; core.CFG = self.tmp; core.DATA = self.tmp
        for k, sub in (("TEAMDIR", "team"), ("TASKDIR", "tasks"), ("REQDIR", "req")):
            d = self.tmp / sub; d.mkdir(); setattr(core, k, d)
        core.LIVE = self.tmp / "live.json"; core.EVENTS = self.tmp / "ev.jsonl"
        old = crew.CREWDIR, crew.ROSTER
        crew.CREWDIR = self.tmp / "crew"; crew.ROSTER = crew.CREWDIR / "roster.json"; crew.CREWDIR.mkdir()
        self.addCleanup(lambda: (setattr(crew, "CREWDIR", old[0]), setattr(crew, "ROSTER", old[1])))
        pane = os.environ.pop("TMUX_PANE", None)                     # the tests act as a person unless they say not
        self.addCleanup(lambda: pane and os.environ.__setitem__("TMUX_PANE", pane))
        core.update_projects(lambda db: db.update({
            "alpha": {"dir": str(self.tmp), "crew": True}, "neodelta": {"dir": str(self.tmp), "alias": "scm"},
            "empty": {"dir": str(self.tmp)}, "far": {"host": "x", "crew": True}}))

    def put(self, project, tid, status, age_days=0, **more):
        t = {"id": tid, "title": f"task {tid}", "status": status, "owner": "", "result": "", "detail": "",
             "created": NOW - 30 * 86400, "updated": NOW - age_days * 86400, **more}
        with core._Board(project) as ts: ts.append(t)

    def ids(self, b): return {c["id"]: [x["id"] for x in c["cards"]] for c in b["columns"]}


class Board(Base):
    def test_columns_projects_and_the_done_cut(self):
        self.put("alpha", "aaa111", "todo"); self.put("alpha", "bbb222", "doing", owner="Lead")
        self.put("neodelta", "ccc333", "blocked", owner="w-x-1")
        self.put("neodelta", "ddd444", "done", 6.9); self.put("neodelta", "eee555", "done", 7.1)
        self.put("alpha", "fff666", "todo", 40)                       # only Done has a time limit
        b = kanban.board(now=NOW)
        self.assertEqual([c["name"] for c in b["columns"]], ["To do", "Doing", "Blocked", "Done"])
        self.assertEqual(self.ids(b), {"todo": ["aaa111", "fff666"], "doing": ["bbb222"], "blocked": ["ccc333"], "done": ["ddd444"]})
        self.assertEqual({p["alias"] for p in b["projects"]}, {"alpha", "scm"})        # no empty or remote boards
        doing = b["columns"][1]["cards"][0]; blocked = b["columns"][2]["cards"][0]
        self.assertEqual((doing["owner"], doing["owner_color"]), ("@alpha", palette.slot("alpha")))
        self.assertEqual((blocked["owner"], blocked["color"], blocked["owner_color"]),
                         ("w-x-1", palette.slot("scm"), palette.slot("w-x-1")))
        self.assertEqual((doing["initial"], blocked["initial"], doing["icon"]), ("A", "W", ""))     # no profile: the first letter
        profiles.set_profile("alpha", "flame")
        self.assertEqual(kanban.board(now=NOW)["columns"][1]["cards"][0]["icon"], "flame")
        self.assertEqual(self.ids(kanban.board("neodelta", now=NOW))["todo"], [])

    def test_flow_counts_today(self):
        since = NOW - 3600
        self.put("alpha", "a1", "done"); self.put("alpha", "a2", "doing"); self.put("alpha", "a3", "todo", 1)
        self.put("neodelta", "n1", "blocked"); self.put("neodelta", "n2", "done", 2)
        flow = {f["alias"]: (f["moved"], f["done"]) for f in kanban.board(since=since, now=NOW)["flow"]}
        self.assertEqual(flow, {"alpha": (2, 1), "scm": (1, 0)})

    def test_links(self):
        got = kanban.links("PR https://github.com/k/dev-raid/pull/12. Live at (https://app.satela.com.br/x), "
                           "again https://github.com/k/dev-raid/pull/12/files, branch https://github.com/k/dev-raid/tree/x, "
                           "http://insecure.example and https://localhost:3000")
        self.assertEqual([(x["kind"], x["label"]) for x in got], [("pr", "PR #12"), ("site", "app.satela.com.br")])
        self.assertEqual(got[1]["url"], "https://app.satela.com.br/x")
        self.assertEqual(kanban.links(None), [])

    def test_detail_has_result_workers_and_lines(self):
        self.put("alpha", "abc123", "done", result="see https://github.com/k/r/pull/3", detail="long text")
        (crew.CREWDIR / "alpha").mkdir()
        core.write_json_atomic(crew.CREWDIR / "alpha" / "results.json", [
            {"worker": "w-1", "task": "Board task abc123: do it", "status": "done", "summary": "did it"},
            {"worker": "w-2", "task": "Board task abc1234", "status": "done"}])
        core.team_post("alpha", "Lead", "all", "working on abc123 now")        # mirrored to #main: shown once
        core.team_post("alpha", "Lead", "all", "xabc123 is something else")
        core.team_post(crew.GENERAL, core.HUMAN, "luna", "how is abc123?")
        d = kanban.detail("alpha", "abc123")
        self.assertEqual((d["detail"], d["links"][0]["label"]), ("long text", "PR #3"))
        self.assertEqual([w["worker"] for w in d["workers"]], ["w-1"])
        self.assertEqual([x["text"] for x in d["lines"]], ["working on abc123 now", "how is abc123?"])
        self.assertRaises(ValueError, kanban.detail, "alpha", "nope")
        self.assertRaises(ValueError, kanban.detail, "../x", "abc123")


class Move(Base):
    def test_kleber_moves_a_card(self):
        self.put("alpha", "aaa111", "doing", 3, owner="Lead")
        c = kanban.move("alpha", "aaa111", "blocked", core.HUMAN)
        self.assertEqual((c["status"], c["owner"]), ("blocked", "@alpha"))
        self.assertGreater(c["updated"], NOW - 60)
        self.assertEqual(kanban.move("alpha", "aaa111", "todo", core.HUMAN)["owner"], "")   # back to the queue: free
        said = [m["text"] for m in core.team_read("alpha")]
        self.assertEqual(len(said), 2); self.assertIn("from doing to blocked", said[0])
        kanban.move("alpha", "aaa111", "todo", core.HUMAN)             # no change: nothing is said
        self.assertEqual(len(core.team_read("alpha")), 2)
        self.assertEqual(core.team_read(crew.GENERAL), [])
        self.assertRaises(ValueError, kanban.move, "alpha", "aaa111", "later", core.HUMAN)
        self.assertRaises(ValueError, kanban.move, "alpha", "zzz", "done", core.HUMAN)

    def test_agents_cannot_move(self):
        self.put("alpha", "aaa111", "todo")
        self.assertRaises(PermissionError, kanban.move, "alpha", "aaa111", "done", "Lead")
        token = core.CALLER.set("luna")                                # a server acting for an agent
        try: self.assertRaises(PermissionError, kanban.move, "alpha", "aaa111", "done", core.HUMAN)
        finally: core.CALLER.reset(token)
        self.assertEqual(core.task_list("alpha")[0]["status"], "todo")


class Api(Base):
    def setUp(self):
        super().setUp()
        self.srv = web.make_server(0, no_auth=True)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close); self.addCleanup(self.srv.shutdown)
        self.base = f"http://127.0.0.1:{self.srv.server_port}/raid/api/"

    def call(self, path, body=None, raid=True):
        h = {"Content-Type": "application/json", **({"X-Raid": "1"} if raid else {})} if body is not None else {}
        r = urllib.request.Request(self.base + path, headers=h, data=None if body is None else json.dumps(body).encode())
        try:
            with urllib.request.urlopen(r, timeout=10) as res: return res.status, json.loads(res.read())
        except urllib.error.HTTPError as e: return e.code, json.loads(e.read() or b"{}")

    def test_read_move_and_refusals(self):
        self.put("alpha", "aaa111", "todo")
        code, b = self.call("kanban"); self.assertEqual((code, self.ids(b)["todo"]), (200, ["aaa111"]))
        self.assertEqual(self.call("kanban/task?project=alpha&id=aaa111")[1]["title"], "task aaa111")
        body = {"project": "alpha", "id": "aaa111", "status": "doing"}
        self.assertEqual(self.call("kanban/move", body, raid=False)[0], 403)
        code, r = self.call("kanban/move", body); self.assertEqual((code, r["task"]["status"]), (200, "doing"))
        orig = crew.is_human
        crew.is_human = lambda: False
        try: self.assertEqual(self.call("kanban/move", {**body, "status": "done"})[0], 403)
        finally: crew.is_human = orig
        self.assertEqual(core.task_list("alpha")[0]["status"], "doing")


if __name__ == "__main__":
    unittest.main()
