import unittest
from cmconv import to_html

CASES = [
    ("# foo\n", "<h1>foo</h1>\n"),
    ("\tfoo\tbaz\t\tbim\n", "<pre><code>foo\tbaz\t\tbim\n</code></pre>\n"),
    ("- foo\n- bar\n", "<ul>\n<li>foo</li>\n<li>bar</li>\n</ul>\n"),
    ("- foo\n\n- bar\n", "<ul>\n<li>\n<p>foo</p>\n</li>\n<li>\n<p>bar</p>\n</li>\n</ul>\n"),
    ("*foo **bar** baz*\n", "<p><em>foo <strong>bar</strong> baz</em></p>\n"),
    ("[foo]: /url \"title\"\n\n[foo]\n", "<p><a href=\"/url\" title=\"title\">foo</a></p>\n"),
    ("> a\nb\n", "<blockquote>\n<p>a\nb</p>\n</blockquote>\n"),
    ("Foo\n---\n", "<h2>Foo</h2>\n"),
    ("```ruby\ndef\n```\n", "<pre><code class=\"language-ruby\">def\n</code></pre>\n"),
    ("<div>\n*a*\n</div>\n", "<div>\n*a*\n</div>\n"),
    ("![foo *bar*](/url)\n", "<p><img src=\"/url\" alt=\"foo bar\" /></p>\n"),
    ("a  \nb\n", "<p>a<br />\nb</p>\n"),
    ("<http://a.b/c>\n", "<p><a href=\"http://a.b/c\">http://a.b/c</a></p>\n"),
    ("1. a\n   - b\n", "<ol>\n<li>a\n<ul>\n<li>b</li>\n</ul>\n</li>\n</ol>\n"),
    ("- a\n  > b\n", "<ul>\n<li>a\n<blockquote>\n<p>b</p>\n</blockquote>\n</li>\n</ul>\n"),
    ("`` `a` ``\n", "<p><code>`a`</code></p>\n"),
    ("&copy; \\*x\\*\n", "<p>© *x*</p>\n"),
    ("***\n", "<hr />\n"),
    ("-\n  foo\n", "<ul>\n<li>foo</li>\n</ul>\n"),
    ("*a*b_c_\n__a__\n", "<p><em>a</em>b_c_\n<strong>a</strong></p>\n"),
    ("[link](</my uri>)\n", "<p><a href=\"/my%20uri\">link</a></p>\n"),
    ("[a](/u%20 \"t\")\n", "<p><a href=\"/u%20\" title=\"t\">a</a></p>\n"),
]


class T(unittest.TestCase):
    def test_all(self):
        for md, html in CASES:
            with self.subTest(md=md):
                self.assertEqual(to_html(md), html)


if __name__ == "__main__":
    unittest.main()
