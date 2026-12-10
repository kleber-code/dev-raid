"""Profile icons (raidpoint/profiles.py): store, the set_profile tool, /avatar and the icon on feed cards."""
import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401  (own temp home, before raidpoint)
from raidpoint import core, crew, hub, palette, profiles, tools   # noqa: E402


class Profiles(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp(prefix="devraid-test-"))
        (tmp / "team").mkdir()
        for p in (mock.patch.object(core, "DATA", tmp), mock.patch.object(core, "TEAMDIR", tmp / "team")):
            p.start(); self.addCleanup(p.stop)

    def test_fallback_is_the_letter_in_its_colour(self):
        p = profiles.get("@satela")
        self.assertEqual((p["icon"], p["image_url"], p["color"]), ("S", "", palette.slot("satela")))

    def test_set_get_and_aliases(self):
        profiles.set_profile("@Satela", "🛰️")
        self.assertEqual(profiles.get("satela")["icon"], "🛰️")
        self.assertEqual(profiles.get("satela")["color"], "agent-2")
        profiles.set_profile("you", "👑")
        self.assertEqual(profiles.get("human")["icon"], "👑")
        self.assertEqual(set(json.loads((core.DATA / "crew" / "profiles.json").read_text())), {"satela", "human"})
        self.assertIn("luna", profiles.all_profiles())
        profiles.set_profile("satela")
        self.assertEqual(profiles.get("satela")["icon"], "S")

    def test_bad_values_refused(self):
        for icon in ("two words", "x" * 9, "boss", "a\nb", "‮ab"):
            with self.assertRaises(ValueError, msg=repr(icon)): profiles.set_profile("raid", icon)
        for url in ("http://x.com/a.png", "javascript:alert(1)", "data:image/png;base64,AA", "https://", "https://u:p@x.com/a",
                    "https://x.com/a b", "https://x.com/" + "a" * 500):
            with self.assertRaises(ValueError, msg=url): profiles.set_profile("raid", "🚀", url)
        for icon in ("🚀", "👩🏽‍💻", "★", "π", "R2"): profiles.set_profile("raid", icon)

    def test_slash_avatar_is_kleber(self):
        self.assertIn("🦊", crew.chat("_general", "/avatar 🦊"))
        crew.chat("_general", "/avatar https://example.com/me.png")
        p = profiles.get("you")
        self.assertEqual((p["icon"], p["image_url"]), ("🦊", "https://example.com/me.png"))
        crew.chat("_general", "/avatar off")
        self.assertEqual(profiles.get("you")["icon"], "H")

    def test_who_may_set(self):
        call = lambda: tools.t_set_profile({"project": "p", "icon": "🚀"})
        with mock.patch.object(tools, "_proj", lambda a: "p"), mock.patch.object(crew, "alias_of", lambda p: "scm"):
            for who in ("w-web-1", "Shell", core.HUMAN):
                with mock.patch.object(core, "whoami", lambda p=None, who=who: who):
                    with self.assertRaises(ValueError, msg=who): call()
            with mock.patch.object(core, "whoami", lambda p=None: "Lead"):
                self.assertEqual(call()["name"], "scm")
        r = hub.handle(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                   "params": {"name": "set_profile", "arguments": {"icon": "🌙"}}}).encode())
        self.assertFalse(r["result"]["isError"], r)
        self.assertEqual(profiles.get("luna")["icon"], "🌙")

    def test_card_carries_icon(self):
        profiles.set_profile("human", "👑", "https://example.com/k.png")
        core.team_post("_general", core.HUMAN, "luna", "hi")
        core.team_post("_general", "luna", core.HUMAN, "hello")
        mine, hers = crew.feed("_general")[-2:]
        self.assertEqual((mine["icon"], mine["image_url"], mine["color"]), ("👑", "https://example.com/k.png", "human"))
        self.assertEqual(hers["icon"], "L")
        self.assertNotIn("image_url", hers)


if __name__ == "__main__":
    unittest.main()
