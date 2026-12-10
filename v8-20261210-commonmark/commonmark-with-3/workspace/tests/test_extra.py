"""Robustness and API tests beyond the spec examples."""
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from cmconv import to_html  # noqa: E402


class ExtraTests(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(to_html(""), "")

    def test_crlf_and_cr(self):
        self.assertEqual(to_html("a\r\nb\rc\n"), "<p>a\nb\nc</p>\n")

    def test_nul(self):
        self.assertEqual(to_html("a\x00b"), "<p>a\ufffdb</p>\n")

    def test_deep_nesting_no_recursion_error(self):
        self.assertIn("<blockquote>", to_html(">" * 5000 + " x"))
        self.assertIn("<strong>", to_html("*" * 20000 + "a" + "*" * 20000))

    def test_unterminated_things(self):
        for s in ["[", "![", "[a](", "<a", "`", "&", "&#", "\\", "[a]: ", "```", "<!--"]:
            to_html(s)

    def test_fuzz_no_crash(self):
        rnd = random.Random(7)
        alpha = list("*_`[]()>-+#<&!\\a\"'=~:| \t\n") + ["1.", "<a>", "```", "    "]
        for _ in range(3000):
            to_html("".join(rnd.choice(alpha) for _ in range(rnd.randint(1, 40))))


if __name__ == "__main__":
    unittest.main()
