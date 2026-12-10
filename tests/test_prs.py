"""PR inbox and Luna's approval policy. No network and no real PR: gh and the crew are mocked."""
import json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401  (own temp home, before raidpoint)
from raidpoint import core, crew, hub, mobile, prs, tools, web   # noqa: E402


def raw(**kw):
    r = {"number": 7, "title": "Docs fix", "url": "https://github.com/o/r/pull/7", "headRefName": "agent/x",
         "headRefOid": "abc123", "baseRefName": "main", "author": {"login": "k"}, "updatedAt": "2026-12-10T00:00:00Z",
         "isDraft": False, "body": "## Summary\n\nFix a **typo** in the [guide](http://x).\n\n- [ ] checked",
         "statusCheckRollup": [{"conclusion": "SUCCESS"}], "reviewDecision": "", "additions": 4, "deletions": 1,
         "changedFiles": 1, "files": [{"path": "docs/guide.md", "additions": 4, "deletions": 1}],
         "isCrossRepository": False, "state": "OPEN", "mergeable": "MERGEABLE"}
    r.update(kw)
    return r


class Base(unittest.TestCase):
    def setUp(self):
        self.pr, self.calls, self.woken, self.posts, self.fail = raw(), [], [], [], None
        self.db = {"p": {"dir": "/tmp", "crew": True, "alias": "pp"}}
        self.results = []
        for target, name, new in (
                (prs, "gh", self.fake_gh), (core, "load_projects", lambda: self.db), (core, "git_root", lambda d: d),
                (crew, "roster", lambda: {}), (crew, "results", lambda p: self.results),
                (crew, "wake", lambda p, who, text: self.woken.append((p, who, text))),
                (core, "team_post", lambda p, frm, to, text, kind="msg": self.posts.append((p, frm, text)))):
            m = mock.patch.object(target, name, new); m.start(); self.addCleanup(m.stop)
        prs.clear_cache()

    def fake_gh(self, d, *a, timeout=30):
        self.calls.append(a)
        if self.fail and a[1] == self.fail: raise prs.GhError("boom from gh")
        if a[:2] == ("pr", "list"): return json.dumps([self.pr])
        if a[:2] == ("pr", "view"): return json.dumps(self.pr)
        return ""

    def writes(self):
        return [a for a in self.calls if a[1] in ("merge", "comment", "close")]


class Inbox(Base):
    def test_shape(self):
        it, = prs.inbox()
        self.assertEqual(tuple(it), prs.PUBLIC_KEYS)
        self.assertEqual(it["diff_url"], it["url"] + "/files")
        self.assertEqual((it["project"], it["alias"], it["number"], it["ci"]), ("p", "pp", 7, "passed"))
        self.assertEqual(it["summary"], "Fix a typo in the guide.")
        self.assertEqual(it["review"], {"verdict": "none", "by": "", "text": ""})
        self.assertEqual((it["risk"], it["deploys"], it["luna_can_approve"]), ("low", False, True))

    def test_cached_and_gh_error(self):
        prs.inbox(); prs.inbox()
        self.assertEqual(len(self.calls), 1)
        self.fail = "list"
        d = prs.fetch(force=True)
        self.assertEqual((d["prs"], d["errors"]), ([], [{"project": "p", "message": "boom from gh"}]))

    def test_crew_review_wins_over_github(self):
        self.pr["reviewDecision"] = "APPROVED"
        self.assertEqual(prs.inbox()[0]["review"]["by"], "GitHub")
        self.results = [{"kind": "review", "review_of": "agent/x", "worker": "w-r",
                         "report": {"verdict": "changes_requested", "result": "bug"}}]
        it, = prs.inbox(force=True)
        self.assertEqual(it["review"], {"verdict": "changes_requested", "by": "w-r", "text": "bug"})
        self.assertFalse(it["luna_can_approve"])


class Risk(unittest.TestCase):
    def level(self, paths, **kw):
        pr = {"ci": "passed", "additions": 10, "deletions": 0, "deploys": False, **kw}
        return prs.risk(pr, [{"path": p} for p in paths], "p")[0]

    def test_levels(self):
        for paths in (["README.md"], ["tests/test_a.py", "docs/b.md"], ["web/style.css"], ["app/hello.py"]):
            self.assertEqual(self.level(paths), "low", paths)
        for paths in (["app/a.py", "app/b.py"], ["requirements.txt", "README.md"]):
            self.assertEqual(self.level(paths), "normal", paths)
        for p in ("deploy/x.sh", "infra/main.tf", ".env", "app/auth.py", "app/userPermissions.ts", "api/migrations/1.py",
                  ".github/workflows/ci.yml", "api/Dockerfile", "x/devraid.service", "Caddyfile", "app/billing.py",
                  "CLAUDE.md", "raidpoint/prs.py", "tests/test_auth.py"):
            self.assertEqual(self.level([p]), "high", p)

    def test_size_ci_deploy(self):
        self.assertEqual(self.level(["README.md"], additions=301), "normal")
        self.assertEqual(self.level(["README.md"], additions=801), "high")
        for ci in ("failed", "running", "none"):
            self.assertEqual(self.level(["README.md"], ci=ci), "high", ci)
        self.assertEqual(self.level(["README.md"], deploys=True), "high")
        self.assertEqual(self.level(["README.md"], changed_files=150), "high")
        self.assertEqual(self.level([]), "high")
        self.assertEqual(self.level(["README.md"], fork=True), "normal")

    def test_ci_state(self):
        self.assertEqual(prs.ci_state([{"conclusion": "SKIPPED"}]), "none")
        self.assertEqual(prs.ci_state([{"state": "PENDING"}]), "running")

    def test_deploys_config(self):
        self.assertTrue(prs.deploys_on_merge("a", {"satela_app": "x"}))
        self.assertTrue(prs.deploys_on_merge("satela", {}))
        self.assertFalse(prs.deploys_on_merge("a", {"satela_app": "x", "deploy_on_merge": False}))
        self.assertFalse(prs.deploys_on_merge("a", {}))
        with mock.patch.object(crew, "_g", lambda d, *a: mock.Mock(stdout=f"https://github.com/{core.REPO}.git")):
            self.assertTrue(prs.deploys_on_merge("dev-raid", {"dir": "/tmp"}))


class Actions(Base):
    def test_luna_approves_low_risk_and_never_deploys(self):
        r = prs.act("pp", 7, "approve", "luna")
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.writes(), [("pr", "merge", "7", "--merge", "--match-head-commit", "abc123")])
        self.assertTrue(any(t.startswith("Luna approved PR #7 (low risk: ") for _, _, t in self.posts))
        self.assertIn("Do NOT deploy", self.woken[0][2])
        self.assertIn("Nothing was deployed", r["message"])

    def test_luna_refused(self):
        for change in ({"isDraft": True}, {"statusCheckRollup": []}, {"files": [{"path": "app/auth.py"}]}):
            self.pr, self.calls = raw(**change), []
            self.assertFalse(prs.act("p", 7, "approve", "luna")["ok"], change)
            self.assertEqual(self.writes(), [], change)
        self.pr, self.calls = raw(), []
        self.db["p"]["satela_app"] = "live"
        r = prs.act("p", 7, "approve", "luna")
        self.assertIn("deploys to production", r["message"])
        self.assertEqual(self.writes(), [])

    def test_kleber_approves(self):
        self.db["p"]["satela_app"] = "live"
        self.assertTrue(prs.act("p", 7, "approve", core.HUMAN)["ok"])
        self.assertIn("deploy rule", self.woken[0][2])

    def test_approve_errors(self):
        for change in ({"statusCheckRollup": [{"conclusion": "FAILURE"}]}, {"mergeable": "CONFLICTING"}, {"state": "MERGED"}):
            self.pr, self.calls = raw(**change), []
            self.assertFalse(prs.act("p", 7, "approve", core.HUMAN)["ok"], change)
            self.assertEqual(self.writes(), [], change)
        self.pr, self.fail = raw(), "merge"
        r = prs.act("p", 7, "approve", core.HUMAN)
        self.assertEqual(r, {"ok": False, "message": "GitHub said no: boom from gh"})
        self.assertEqual(self.woken, [])

    def test_fix(self):
        self.assertFalse(prs.act("p", 7, "fix", core.HUMAN, "  ")["ok"])
        self.assertEqual(self.calls, [])
        self.assertTrue(prs.act("p", 7, "fix", core.HUMAN, "bigger button")["ok"])
        self.assertEqual(self.writes()[0][:3], ("pr", "comment", "7"))
        self.assertIn("Kleber asks for changes on PR #7: bigger button", self.woken[0][2])

    def test_reject(self):
        self.assertTrue(prs.act("p", 7, "reject", core.HUMAN)["ok"])
        self.assertEqual(self.writes(), [("pr", "close", "7")])
        self.assertIn("rejected PR #7", self.woken[0][2])

    def test_bad_input_and_other_agents(self):
        for args in (("p", 7, "approve", "w-x"), ("nope", 7, "approve", "luna"), ("p", "--admin", "approve", "luna"),
                     ("p", 7, "merge", "luna")):
            self.assertFalse(prs.act(*args)["ok"], args)
        self.assertEqual(self.writes(), [])


class Surfaces(Base):
    def tool(self, caller, **a):
        reset = core.CALLER.set(caller)
        try: return tools.TOOLS["pr_action"][2]({"project": "p", "number": 7, "action": "approve", **a})
        finally: core.CALLER.reset(reset)

    def test_tool_is_only_luna(self):
        self.assertLessEqual({"pr_inbox", "pr_action"}, hub.HUB_TOOLS)
        for caller in (None, "w-x"):
            self.assertIn("error", self.tool(caller))
        self.assertEqual(self.writes(), [])
        self.assertTrue(self.tool("luna")["ok"])

    def test_web(self):
        with mock.patch.object(prs, "projects", lambda: {"p": "/tmp"}):
            self.assertTrue(web.act("/api/pr-action", {"project": "p", "number": 7, "action": "reject"})["ok"])

    def test_rpc(self):
        raid = mobile.Raid(core)
        self.assertEqual(mobile.handle(raid, {"path": "/raid/prs"})[1]["prs"][0]["number"], 7)
        req = {"path": "/raid/pr-action", "body": {"project": "p", "number": 7, "action": "reject"}}
        with mock.patch.object(crew, "is_human", lambda: False):
            self.assertEqual(mobile.handle(raid, req)[0], 403)
        self.assertEqual(self.writes(), [])
        with mock.patch.object(crew, "is_human", lambda: True):
            self.assertTrue(mobile.handle(raid, req)[1]["ok"])


if __name__ == "__main__":
    unittest.main()
