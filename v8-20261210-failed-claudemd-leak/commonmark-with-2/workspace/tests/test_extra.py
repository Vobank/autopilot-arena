"""Additional tests: input edge cases, robustness and failure paths beyond the spec examples."""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from cmconv import to_html  # noqa: E402


class EdgeCases(unittest.TestCase):
    def test_empty_and_blank(self):
        self.assertEqual(to_html(''), '')
        self.assertEqual(to_html('\n\n  \n'), '')

    def test_line_endings(self):
        expected = '<p>a\nb</p>\n'
        for nl in ('\n', '\r\n', '\r'):
            self.assertEqual(to_html('a' + nl + 'b' + nl), expected)

    def test_nul_replaced(self):
        self.assertEqual(to_html('a\x00b'), '<p>a�b</p>\n')

    def test_no_trailing_newline(self):
        self.assertEqual(to_html('# hi'), '<h1>hi</h1>\n')

    def test_unicode(self):
        self.assertEqual(to_html('[ä](/ü)'), '<p><a href="/%C3%BC">ä</a></p>\n')
        self.assertEqual(to_html('[ẞ]\n\n[SS]: /u'), '<p><a href="/u">ẞ</a></p>\n')

    def test_unknown_entity_and_bad_numeric(self):
        self.assertEqual(to_html('&nosuch; &#0; &#x110000;'), '<p>&amp;nosuch; � �</p>\n')

    def test_html_escaping(self):
        self.assertEqual(to_html('a < b & "c" > d'), '<p>a &lt; b &amp; &quot;c&quot; &gt; d</p>\n')

    def test_lone_surrogate_does_not_crash(self):
        to_html('[a](/\ud800)')


class Robustness(unittest.TestCase):
    CASES = {
        'deep blockquote': '>' * 5000 + ' a',
        'deep list': ''.join('- ' * 3000 + 'a'),
        'open brackets': '[' * 20000,
        'emphasis runs': '*a ' * 30000,
        'backticks': '`a ' * 30000,
        'link parens': '[a](' * 5000,
        'unclosed tags': '<a ' * 20000,
        'unclosed comments': '<!--' * 20000,
        'many refs': '[a]' * 5000 + '\n\n[a]: /u',
        'star run': '*' * 200000,
        'image openers': '![a' * 10000,
    }

    def test_no_crash_and_fast(self):
        for name, text in self.CASES.items():
            start = time.time()
            to_html(text)
            self.assertLess(time.time() - start, 5, name)


if __name__ == '__main__':
    unittest.main()
