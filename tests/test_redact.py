import os, unittest
os.environ.setdefault("RAIDPOINT_TESTING", "1")
from raidpoint import core


class Redact(unittest.TestCase):
    def test_a_value_saved_with_a_newline_is_still_hidden(self):
        out = core.redact("error: bad token tok-1234567890abcdef in header", ["tok-1234567890abcdef\n"])
        self.assertNotIn("tok-1234567890abcdef", out)
        self.assertIn("«secret»", out)

    def test_spaces_and_crlf_around_it(self):
        for v in ("  tok-abcdefghijkl  ", "tok-abcdefghijkl\r\n"):
            self.assertEqual(core.redact("x tok-abcdefghijkl y", [v]), "x «secret» y")

    def test_short_or_empty_values_are_ignored(self):
        self.assertEqual(core.redact("abc", ["", None, "ab\n"]), "abc")


if __name__ == "__main__": unittest.main()
