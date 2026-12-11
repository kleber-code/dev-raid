"""Profile icons (raidpoint/profiles.py): store, the set_profile tool, /avatar and the icon on feed cards."""
import os as _os; _os.environ["RAIDPOINT_TESTING"] = "1"
import importlib.util, json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent)); from isolate import setUpModule  # noqa: E402,F401  (own temp home, before raidpoint)
from raidpoint import agent_icons, core, crew, hub, palette, profiles, tools   # noqa: E402


class Profiles(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp(prefix="devraid-test-"))
        (tmp / "team").mkdir()
        for p in (mock.patch.object(core, "DATA", tmp), mock.patch.object(core, "TEAMDIR", tmp / "team")):
            p.start(); self.addCleanup(p.stop)

    def test_default_else_initial_in_its_colour(self):
        p = profiles.get("@satela")
        self.assertEqual((p["icon"], p["initial"], p["image_url"], p["color"]), ("cloud", "S", "", palette.slot("satela")))
        for who, icon in (("raid", "terminal"), ("scm", "store"), ("launcher", "phone"), ("you", "user"), ("suna", "crown")):
            self.assertEqual(profiles.get(who)["icon"], icon, who)
        p = profiles.get("@newbie")
        self.assertEqual((p["icon"], p["initial"], p["featured"]), ("", "N", False))
        self.assertTrue(set(agent_icons.DEFAULTS.values()) <= set(agent_icons.ICONS))

    def test_set_get_and_aliases(self):
        profiles.set_profile("@Satela", "Rocket")
        self.assertEqual(profiles.get("satela")["icon"], "rocket")
        self.assertEqual(profiles.get("satela")["color"], "agent-2")
        profiles.set_profile("you", "leaf")
        self.assertEqual(profiles.get("human")["icon"], "leaf")
        self.assertEqual(set(json.loads((core.DATA / "crew" / "profiles.json").read_text())), {"satela", "human"})
        self.assertIn("luna", profiles.all_profiles())
        profiles.set_profile("satela")
        self.assertEqual(profiles.get("satela")["icon"], "cloud")

    def test_old_emoji_is_ignored(self):
        f = core.DATA / "crew" / "profiles.json"; f.parent.mkdir(parents=True)
        f.write_text(json.dumps({"satela": {"icon": "🛰️"}, "newbie": {"icon": "★"}, "other": {"icon": "crown"},
                                 "luna": {"icon": "🌙"}}))
        self.assertEqual([profiles.get(n)["icon"] for n in ("satela", "newbie", "other", "luna")], ["cloud", "", "", "crown"])
        profiles.apply("https://example.com/n.png", "newbie")            # the picture does not carry the emoji along
        self.assertEqual(json.loads(f.read_text())["newbie"]["icon"], "")

    def test_luna_icon_is_hers_and_fixed(self):
        self.assertTrue(profiles.get("luna")["featured"])
        with self.assertRaisesRegex(ValueError, "reserved"): profiles.set_profile("raid", "crown")
        with self.assertRaisesRegex(ValueError, "reserved"): profiles.set_profile("raid", "user")
        with self.assertRaisesRegex(ValueError, "fixed"): profiles.set_profile("luna", "rocket")
        profiles.set_profile("luna", "crown", "https://example.com/l.png")
        self.assertEqual(profiles.get("luna")["icon"], "crown")

    def test_bad_values_refused(self):
        for icon in ("🚀", "★", "R2", "two words", "boss"):
            with self.assertRaisesRegex(ValueError, "rocket, bolt", msg=repr(icon)): profiles.set_profile("raid", icon)
        for url in ("http://x.com/a.png", "javascript:alert(1)", "data:image/png;base64,AA", "https://", "https://u:p@x.com/a",
                    "https://x.com/a b", "https://x.com/" + "a" * 500):
            with self.assertRaises(ValueError, msg=url): profiles.set_profile("raid", "rocket", url)

    def test_web_module_matches_the_list(self):
        spec = importlib.util.spec_from_file_location("gen", ROOT / "webapp" / "scripts" / "agent_icons.py")
        gen = importlib.util.module_from_spec(spec); spec.loader.exec_module(gen)
        self.assertEqual((ROOT / "webapp" / "src" / "lib" / "agenticons.js").read_text(), gen.render())

    def test_slash_avatar_is_kleber(self):
        self.assertIn("flame", crew.chat("_general", "/avatar flame"))
        crew.chat("_general", "/avatar https://example.com/me.png")
        p = profiles.get("you")
        self.assertEqual((p["icon"], p["image_url"]), ("flame", "https://example.com/me.png"))
        crew.chat("_general", "/avatar off")
        self.assertEqual(profiles.get("you")["icon"], "user")

    def test_who_may_set(self):
        call = lambda: tools.t_set_profile({"project": "p", "icon": "rocket"})
        with mock.patch.object(tools, "_proj", lambda a: "p"), mock.patch.object(crew, "alias_of", lambda p: "scm"):
            for who in ("w-web-1", "Shell", core.HUMAN):
                with mock.patch.object(core, "whoami", lambda p=None, who=who: who):
                    with self.assertRaises(ValueError, msg=who): call()
            with mock.patch.object(core, "whoami", lambda p=None: "Lead"):
                self.assertEqual(call()["name"], "scm")
        r = hub.handle(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                   "params": {"name": "set_profile", "arguments": {"icon": "crown"}}}).encode())
        self.assertFalse(r["result"]["isError"], r)
        self.assertEqual(profiles.get("luna")["icon"], "crown")

    def test_card_carries_icon(self):
        profiles.set_profile("human", "leaf", "https://example.com/k.png")
        core.team_post("_general", core.HUMAN, "luna", "hi")
        core.team_post("_general", "luna", core.HUMAN, "hello")
        mine, hers = crew.feed("_general")[-2:]
        self.assertEqual((mine["icon"], mine["initial"], mine["image_url"], mine["color"]),
                         ("leaf", "H", "https://example.com/k.png", "human"))
        self.assertNotIn("featured", mine)
        self.assertEqual((hers["icon"], hers["featured"]), ("crown", True))
        self.assertNotIn("image_url", hers)


if __name__ == "__main__":
    unittest.main()
