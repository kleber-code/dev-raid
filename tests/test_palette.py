import os, shutil, subprocess, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401  (own temp home, before raidpoint)
from raidpoint import palette


class Palette(unittest.TestCase):
    """pinned examples: every client (nvim, webapp, desktop, Luna, launcher) must give the same answers"""
    def test_fixed_and_leaders(self):
        got = {n: palette.slot(n) for n in ("Kleber", "you", "@Luna", "crew", "raid", "satela", "scm", "suna-dev", "launcher")}
        self.assertEqual(got, {"Kleber": "human", "you": "human", "@Luna": "luna", "crew": "system", "raid": "agent-0",
                               "satela": "agent-2", "scm": "agent-4", "suna-dev": "agent-6", "launcher": "agent-8"})

    def test_fnv_hash(self):
        self.assertEqual(palette.fnv1a(""), 0x811C9DC5)
        self.assertEqual(palette.fnv1a("a"), 0xE40C292C)          # FNV-1a 32 reference value
        self.assertEqual(palette.slot("w-web-tests"), "agent-5")
        self.assertEqual(palette.slot(" @W-Web-Tests "), "agent-5")

    @unittest.skipUnless(shutil.which("nvim"), "nvim not installed")
    def test_nvim_port_gives_the_same_slots(self):
        init = os.path.join(os.path.dirname(__file__), "..", "nvim", "init.lua")
        names = ["Kleber", "you", "@Luna", "crew", "raid", "satela", "scm", "suna-dev", "launcher", "w-web-tests",
                 " @W-Web-Tests ", "@neodelta", "w-nod-chat-1", "a-much-longer-agent-name-0123456789"]
        lua = "local o={} for _,n in ipairs({%s}) do o[#o+1]=RaidPalette.slot(n) end io.stdout:write(table.concat(o,' '))" \
              % ",".join('"%s"' % n for n in names)
        r = subprocess.run(["nvim", "--headless", "-i", "NONE", "-u", init, "-c", "lua " + lua, "-c", "qa!"],
                           capture_output=True, text=True, timeout=60, env={**os.environ, "RAIDPOINT_BIN": "true"})
        self.assertEqual(r.stdout.split(), [palette.slot(n) for n in names], r.stderr)


if __name__ == "__main__":
    unittest.main()
