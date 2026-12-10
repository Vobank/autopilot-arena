import unittest
from cmconv import to_html

CASES = [
    ("\tfoo\tbaz\t\tbim\n", "<pre><code>foo\tbaz\t\tbim\n</code></pre>\n"),
    ("- foo\n\n\tbar\n", "<ul>\n<li>\n<p>foo</p>\n<p>bar</p>\n</li>\n</ul>\n"),
    ("> # Foo\n> bar\n> baz\n", "<blockquote>\n<h1>Foo</h1>\n<p>bar\nbaz</p>\n</blockquote>\n"),
    ("[foo]: /url\n===\n[foo]\n", "<p>===\n<a href=\"/url\">foo</a></p>\n"),
    ("*foo bar*\n", "<p><em>foo bar</em></p>\n"),
    ("a * foo bar*\n", "<p>a * foo bar*</p>\n"),
    ("**foo*bar**\n", "<p><strong>foo*bar</strong></p>\n"),
    ("***strong emph***\n", "<p><em><strong>strong emph</strong></em></p>\n"),
    ("[link](/uri \"title\")\n", "<p><a href=\"/uri\" title=\"title\">link</a></p>\n"),
    ("[link](foo%20b&auml;)\n", "<p><a href=\"foo%20b%C3%A4\">link</a></p>\n"),
    ("![foo *bar*]\n\n[foo *bar*]: train.jpg \"train & tracks\"\n",
     "<p><img src=\"train.jpg\" alt=\"foo bar\" title=\"train &amp; tracks\" /></p>\n"),
    ("[foo [bar](/uri)](/uri)\n", "<p>[foo <a href=\"/uri\">bar</a>](/uri)</p>\n"),
    ("``` \naaa\n```\n", "<pre><code>aaa\n</code></pre>\n"),
    ("- a\n- b\n\n\n- c\n", "<ul>\n<li>\n<p>a</p>\n</li>\n<li>\n<p>b</p>\n</li>\n<li>\n<p>c</p>\n</li>\n</ul>\n"),
    ("-\n  foo\n-\n  ```\n  bar\n  ```\n-\n      baz\n",
     "<ul>\n<li>foo</li>\n<li>\n<pre><code>bar\n</code></pre>\n</li>\n<li>\n<pre><code>baz\n</code></pre>\n</li>\n</ul>\n"),
    ("`` foo ` bar ``\n", "<p><code>foo ` bar</code></p>\n"),
    ("foo\\\nbar\n", "<p>foo<br />\nbar</p>\n"),
    ("&copy; &#35; &#X22;\n", "<p>© # \"</p>\n".replace('"', '&quot;')),
    ("<a href=\"x\">*hi*</a>\n", "<p><a href=\"x\"><em>hi</em></a></p>\n"),
    ("Foo *bar\nbaz*\n====\n", "<h1>Foo <em>bar\nbaz</em></h1>\n"),
    ("1. a\n\n   b\n2. c\n", "<ol>\n<li>\n<p>a</p>\n<p>b</p>\n</li>\n<li>\n<p>c</p>\n</li>\n</ol>\n"),
]


class T(unittest.TestCase):
    def test_cases(self):
        for md, html in CASES:
            with self.subTest(md=md):
                self.assertEqual(to_html(md), html)


if __name__ == "__main__":
    unittest.main()
