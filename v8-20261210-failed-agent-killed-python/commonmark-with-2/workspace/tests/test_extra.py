import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from cmconv import to_html  # noqa: E402


class ExtraTests(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(to_html(""), "")
        self.assertEqual(to_html("\n\n  \n"), "")

    def test_line_endings(self):
        self.assertEqual(to_html("a\r\nb\rc\n"), "<p>a\nb\nc</p>\n")

    def test_nul(self):
        self.assertEqual(to_html("a\0b"), "<p>a\ufffdb</p>\n")

    def test_no_trailing_newline(self):
        self.assertEqual(to_html("# t"), "<h1>t</h1>\n")

    def test_unclosed_constructs(self):
        for s in ["```", "<!--", "[", "![", "`", "*", "> ", "-", "1.", "[a]:", "<a"]:
            to_html(s)

    def test_deep_nesting(self):
        to_html("> " * 3000 + "x")
        to_html("[" * 5000 + "a" + "]" * 5000)


if __name__ == "__main__":
    unittest.main()
