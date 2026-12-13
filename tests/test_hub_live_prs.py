"""live_events masks secrets; prs maps gh output (CI state) to a small shape. No network: gh and live are mocked."""
import json, os, socket, sys, tempfile, threading, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401  (own temp home, before raidpoint)
from raidpoint import core, hub, live, tools   # noqa: E402


class HubLivePrs(unittest.TestCase):
    def test_in_hub_allowlist(self):
        self.assertLessEqual({"live_events", "prs"}, hub.HUB_TOOLS)

    def test_live_events_masks_secrets(self):
        ev = {"events": [{"kind": "text", "text": "token is s3cr3t-VALUE-123"}], "offset": 10, "state": "working"}
        with mock.patch.object(tools, "_proj", lambda a: "p"), mock.patch.object(live, "events", lambda *a, **k: ev), \
             mock.patch.object(core, "secret_names", lambda p: ["K"]), mock.patch.object(core, "secret_get", lambda p, n: "s3cr3t-VALUE-123"):
            r = tools.TOOLS["live_events"][2]({"project": "p"})
        self.assertNotIn("s3cr3t-VALUE-123", json.dumps(r))
        self.assertEqual(r["offset"], 10)

    def test_prs_ci_states(self):
        rows = [{"number": 1, "title": "a", "author": {"login": "k"}, "headRefName": "b1", "url": "u1",
                 "statusCheckRollup": [{"conclusion": "SUCCESS"}]},
                {"number": 2, "title": "b", "author": {"login": "k"}, "headRefName": "b2", "url": "u2",
                 "statusCheckRollup": [{"conclusion": "SUCCESS"}, {"conclusion": "FAILURE"}]},
                {"number": 3, "title": "c", "author": None, "headRefName": "b3", "url": "u3",
                 "statusCheckRollup": [{"status": "IN_PROGRESS"}]},
                {"number": 4, "title": "d", "author": {"login": "k"}, "headRefName": "b4", "url": "u4", "statusCheckRollup": []}]
        done = mock.Mock(returncode=0, stdout=json.dumps(rows), stderr="")
        with mock.patch.object(tools, "_proj", lambda a: "p"), mock.patch.object(core, "pdir", lambda p: "/tmp"), \
             mock.patch("subprocess.run", return_value=done):
            r = tools.TOOLS["prs"][2]({"project": "p"})
        self.assertEqual([x["ci"] for x in r["prs"]], ["passed", "failed", "running", "none"])
        self.assertIsNone(r["prs"][2]["author"])

    def test_prs_gh_error(self):
        bad = mock.Mock(returncode=1, stdout="", stderr="no git remotes found")
        with mock.patch.object(tools, "_proj", lambda a: "p"), mock.patch.object(core, "pdir", lambda p: "/tmp"), \
             mock.patch("subprocess.run", return_value=bad):
            with self.assertRaisesRegex(ValueError, "no git remotes"):
                tools.TOOLS["prs"][2]({"project": "p"})

    def test_silent_or_bad_length_requests_are_dropped(self):
        old = hub.token; hub.token = lambda: "t"; self.addCleanup(setattr, hub, "token", old)
        self.assertEqual(hub.Handler.timeout, hub.IDLE_S)                 # other containers reach the bridge
        srv = hub.make_server("127.0.0.1", 0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close); self.addCleanup(srv.shutdown)
        for length in ("-1", "abc"):
            with socket.create_connection(srv.server_address, timeout=5) as s:
                s.sendall(f"POST /mcp HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer t\r\n"
                          f"Content-Length: {length}\r\n\r\n".encode())
                self.assertIn(b" 400 ", s.recv(200))                      # at once, without waiting for more bytes


if __name__ == "__main__":
    unittest.main()
