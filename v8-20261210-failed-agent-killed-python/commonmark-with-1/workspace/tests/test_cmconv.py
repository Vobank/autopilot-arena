"""Unit tests: every CommonMark 0.31.2 spec example plus extra edge cases."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from cmconv import to_html  # noqa: E402

with open(os.path.join(HERE, "spec.json"), encoding="utf-8") as _f:
    EXAMPLES = json.load(_f)


class SpecTests(unittest.TestCase):
    def test_spec_examples(self):
        for ex in EXAMPLES:
            with self.subTest(example=ex["example"], section=ex["section"]):
                self.assertEqual(to_html(ex["markdown"]), ex["html"])


class EdgeTests(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(to_html(""), "")
        self.assertEqual(to_html("\n\n  \n"), "")

    def test_line_endings(self):
        self.assertEqual(to_html("a\r\nb\rc\n"), "<p>a\nb\nc</p>\n")

    def test_nul_replaced(self):
        self.assertEqual(to_html("a\x00b"), "<p>a\ufffdb</p>\n")

    def test_no_trailing_newline(self):
        self.assertEqual(to_html("# hi"), "<h1>hi</h1>\n")

    def test_deep_nesting_no_recursion_error(self):
        out = to_html("> " * 3000 + "x")
        self.assertIn("x", out)
        out = to_html("*a " * 3000)
        self.assertIn("a", out)

    def test_unclosed_constructs(self):
        self.assertEqual(to_html("```\nfoo"), "<pre><code>foo\n</code></pre>\n")
        self.assertEqual(to_html("[a](<b"), "<p>[a](&lt;b</p>\n")

    def test_pathological_parens_fast(self):
        to_html("[a](" * 5000)

    def test_unknown_entity(self):
        self.assertEqual(to_html("&nosuch;"), "<p>&amp;nosuch;</p>\n")


if __name__ == "__main__":
    unittest.main()
