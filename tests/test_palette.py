import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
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


if __name__ == "__main__":
    unittest.main()
