import os, unittest
from unittest import mock
os.environ.setdefault("RAIDPOINT_TESTING", "1")
from raidpoint import core


class OwnScope(unittest.TestCase):
    """the tmux server must start outside the service that asked for it (a deploy restart killed every agent)"""
    def test_testing_never_wraps(self):
        with mock.patch.dict(os.environ, {"RAIDPOINT_TESTING": "1"}): self.assertEqual(core._own_scope(), [])

    def test_wraps_only_when_no_server(self):
        env = {k: v for k, v in os.environ.items() if k != "RAIDPOINT_TESTING"}
        env["XDG_RUNTIME_DIR"] = "/run/user/1"
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(core.shutil, "which", return_value="/usr/bin/systemd-run"):
            with mock.patch.object(core.subprocess, "run", return_value=mock.Mock(returncode=1)):
                pre = core._own_scope()
                self.assertEqual(pre[:3], ["systemd-run", "--user", "--scope"])
            with mock.patch.object(core.subprocess, "run", return_value=mock.Mock(returncode=0)):
                self.assertEqual(core._own_scope(), [])

    def test_units_keep_agents(self):
        import inspect
        from raidpoint import crew, hub, web
        for f in (crew.install_service, hub, web):
            self.assertIn("KillMode=process", inspect.getsource(f))


if __name__ == "__main__": unittest.main()
