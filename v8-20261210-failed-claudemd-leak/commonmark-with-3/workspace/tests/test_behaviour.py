"""Behaviour tests beyond the spec examples: input handling, failure paths, robustness."""

import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from cmconv import to_html  # noqa: E402


class InputHandling(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(to_html(""), "")
        self.assertEqual(to_html("\n\n  \n"), "")

    def test_non_str_raises_type_error(self):
        for bad in (None, b"abc", 3):
            with self.assertRaises(TypeError):
                to_html(bad)

    def test_line_endings_are_equivalent(self):
        src = "# T\n\n- a\n- b\n\n> q\n"
        expected = to_html(src)
        self.assertEqual(to_html(src.replace("\n", "\r\n")), expected)
        self.assertEqual(to_html(src.replace("\n", "\r")), expected)

    def test_nul_replaced(self):
        self.assertEqual(to_html("a\x00b"), "<p>a\ufffdb</p>\n")

    def test_no_trailing_newline(self):
        self.assertEqual(to_html("hi"), "<p>hi</p>\n")

    def test_unicode(self):
        self.assertEqual(to_html("é *ü* 日本"), "<p>é <em>ü</em> 日本</p>\n")
        self.assertEqual(to_html("[a](/ü)"), '<p><a href="/%C3%BC">a</a></p>\n')


class FailurePaths(unittest.TestCase):
    def test_unclosed_constructs_are_literal(self):
        self.assertEqual(to_html("*a"), "<p>*a</p>\n")
        self.assertEqual(to_html("[a]"), "<p>[a]</p>\n")
        self.assertEqual(to_html("[a](b"), "<p>[a](b</p>\n")
        self.assertEqual(to_html("`a"), "<p>`a</p>\n")
        self.assertEqual(to_html("<a"), "<p>&lt;a</p>\n")
        self.assertEqual(to_html("&nope;"), "<p>&amp;nope;</p>\n")

    def test_invalid_numeric_entities(self):
        self.assertEqual(to_html("&#0;"), "<p>\ufffd</p>\n")
        self.assertEqual(to_html("&#x110000;"), "<p>\ufffd</p>\n")
        self.assertEqual(to_html("&#xD800;"), "<p>\ufffd</p>\n")
        self.assertEqual(to_html("&#12345678;"), "<p>&amp;#12345678;</p>\n")

    def test_unclosed_fence_runs_to_end(self):
        self.assertEqual(to_html("```\na"), "<pre><code>a\n</code></pre>\n")

    def test_unsafe_urls_are_only_escaped_not_filtered(self):
        # CommonMark leaves URL filtering to the application.
        self.assertEqual(to_html('[a](javascript:x"y)'), '<p><a href="javascript:x%22y">a</a></p>\n')


class Robustness(unittest.TestCase):
    def test_deep_nesting_does_not_recurse(self):
        out = to_html(">" * 5000 + "x")
        self.assertTrue(out.startswith("<blockquote>"))
        out = to_html("*a " * 3000 + "b" + "* " * 3000)
        self.assertIn("<em>", out)
        out = to_html("[" * 5000 + "a" + "]" * 5000)
        self.assertIn("a", out)

    def test_random_input_never_raises(self):
        rnd = random.Random(7)
        toks = list("*_`[]()<>&!\\#-+=~>\t \n.1:\"'") + ["---", "```", "    ", "> ", "- ", "1. ", "[a]: /u\n", "<div>"]
        for _ in range(3000):
            s = "".join(rnd.choice(toks) for _ in range(rnd.randint(1, 40)))
            to_html(s)

    def test_pathological_inputs_finish(self):
        for s in ("`a" * 20000, "[a](" * 5000, "*a_" * 10000, "<a " * 10000, "&" * 20000):
            to_html(s)


if __name__ == "__main__":
    unittest.main()
