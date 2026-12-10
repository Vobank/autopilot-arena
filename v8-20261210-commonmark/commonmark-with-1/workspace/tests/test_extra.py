"""Extra tests: input edge cases, failure paths, robustness (beyond the spec examples)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from cmconv import to_html  # noqa: E402


class EdgeCases(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(to_html(""), "")
        self.assertEqual(to_html("\n\n  \n"), "")

    def test_line_endings(self):
        self.assertEqual(to_html("a\r\nb\rc\n"), "<p>a\nb\nc</p>\n")

    def test_nul_replaced(self):
        self.assertEqual(to_html("a\x00b"), "<p>a�b</p>\n")

    def test_non_string_rejected(self):
        with self.assertRaises(TypeError):
            to_html(b"abc")

    def test_invalid_entities_left_alone(self):
        self.assertEqual(to_html("&nosuchentity; &#; &#x110000;"),
                         "<p>&amp;nosuchentity; &amp;#; �</p>\n")

    def test_unclosed_constructs_are_text(self):
        self.assertEqual(to_html("[a](b"), "<p>[a](b</p>\n")
        self.assertEqual(to_html("<a href"), "<p>&lt;a href</p>\n")
        self.assertEqual(to_html("`a"), "<p>`a</p>\n")

    def test_unmatched_reference_is_text(self):
        self.assertEqual(to_html("[nope]"), "<p>[nope]</p>\n")

    def test_reference_first_definition_wins(self):
        self.assertEqual(to_html("[a]\n\n[a]: /1\n[a]: /2"),
                         '<p><a href="/1">a</a></p>\n')

    def test_unicode_case_fold_label(self):
        self.assertEqual(to_html("[ẞ]\n\n[SS]: /url"),
                         '<p><a href="/url">ẞ</a></p>\n')

    def test_html_escaping(self):
        self.assertEqual(to_html('a < b & "c"'), "<p>a &lt; b &amp; &quot;c&quot;</p>\n")


class Robustness(unittest.TestCase):
    def test_deep_nesting_does_not_overflow(self):
        out = to_html("> " * 3000 + "x")
        self.assertTrue(out.count("<blockquote>") == 3000)
        to_html("*a_" * 5000)
        to_html("[" * 5000 + "]" * 5000)

    def test_pathological_parens_fast(self):
        to_html("[a](" * 5000)


if __name__ == "__main__":
    unittest.main()
