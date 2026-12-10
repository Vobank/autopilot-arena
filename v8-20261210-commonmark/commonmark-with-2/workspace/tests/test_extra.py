"""Behaviour beyond the literal spec examples: input hygiene, limits, CLI."""

import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from cmconv import to_html  # noqa: E402


class ExtraTests(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(to_html(""), "")
        self.assertEqual(to_html("\n\n  \n"), "")

    def test_line_endings(self):
        want = "<p>a\nb</p>\n"
        self.assertEqual(to_html("a\r\nb"), want)
        self.assertEqual(to_html("a\rb"), want)
        self.assertEqual(to_html("a\nb\n"), want)

    def test_nul_replaced(self):
        self.assertEqual(to_html("a\0b"), "<p>a�b</p>\n")

    def test_invalid_numeric_entities(self):
        self.assertEqual(to_html("&#0; &#x110000; &#xD800;"), "<p>� � �</p>\n")
        self.assertEqual(to_html("&#1234567; &bogus;"), "<p>� &amp;bogus;</p>\n")

    def test_deep_nesting_no_recursion_error(self):
        out = to_html(">" * 3000 + " x")
        self.assertEqual(out.count("<blockquote>"), 3000)
        out = to_html("*a " * 3000 + "[" * 3000)
        self.assertIn("[", out)
        out = to_html("[a](" * 500)
        self.assertTrue(out.startswith("<p>"))

    def test_unterminated_constructs_are_literal(self):
        self.assertEqual(to_html("`a"), "<p>`a</p>\n")
        self.assertEqual(to_html("<a"), "<p>&lt;a</p>\n")
        self.assertEqual(to_html("[a](<b"), "<p>[a](&lt;b</p>\n")
        self.assertEqual(to_html("```\na"), "<pre><code>a\n</code></pre>\n")
        self.assertEqual(to_html("[a]: "), "<p>[a]:</p>\n")

    def test_url_encoding(self):
        self.assertEqual(to_html('[a](/é "t")'), '<p><a href="/%C3%A9" title="t">a</a></p>\n')
        self.assertEqual(to_html("[a](/é)"), '<p><a href="/%C3%A9">a</a></p>\n')
        self.assertEqual(to_html("[a](/%zz)"), '<p><a href="/%25zz">a</a></p>\n')

    def test_cli_stdin_and_file(self):
        r = subprocess.run([sys.executable, "-m", "cmconv"], input=b"# hi\n", cwd=ROOT,
                           capture_output=True)
        self.assertEqual(r.stdout, b"<h1>hi</h1>\n")
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.md")
            with open(p, "wb") as f:
                f.write("*é*".encode("utf-8"))
            r = subprocess.run([sys.executable, "-m", "cmconv", p], cwd=ROOT, capture_output=True)
            self.assertEqual(r.stdout.decode("utf-8"), "<p><em>é</em></p>\n")
            r = subprocess.run([sys.executable, "-m", "cmconv", os.path.join(d, "nope")],
                               cwd=ROOT, capture_output=True)
            self.assertEqual(r.returncode, 1)


if __name__ == "__main__":
    unittest.main()
