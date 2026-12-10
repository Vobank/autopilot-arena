import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from cmconv import to_html

CASES = [
    ("# foo\n", "<h1>foo</h1>\n"),
    ("- a\n  - b\n", "<ul>\n<li>a\n<ul>\n<li>b</li>\n</ul>\n</li>\n</ul>\n"),
    ("- a\n\n- b\n", "<ul>\n<li>\n<p>a</p>\n</li>\n<li>\n<p>b</p>\n</li>\n</ul>\n"),
    ("*foo **bar** baz*\n", "<p><em>foo <strong>bar</strong> baz</em></p>\n"),
    ('[foo]: /url "t"\n\n[foo]\n', '<p><a href="/url" title="t">foo</a></p>\n'),
    ("![a *b*](/u)\n", '<p><img src="/u" alt="a b" /></p>\n'),
    ("    code\n", "<pre><code>code\n</code></pre>\n"),
    ("```ruby\nx\n```\n", '<pre><code class="language-ruby">x\n</code></pre>\n'),
    ("> a\nb\n", "<blockquote>\n<p>a\nb</p>\n</blockquote>\n"),
    ("Foo\n---\n", "<h2>Foo</h2>\n"),
    ("<http://a.b>\n", '<p><a href="http://a.b">http://a.b</a></p>\n'),
    ("a  \nb\n", "<p>a<br />\nb</p>\n"),
    ("1. a\n2. b\n", "<ol>\n<li>a</li>\n<li>b</li>\n</ol>\n"),
    ("<div>\n*a*\n</div>\n", "<div>\n*a*\n</div>\n"),
    ("&copy; `a  b`\n", "<p>© <code>a  b</code></p>\n"),
    ("-\tfoo\n", "<ul>\n<li>foo</li>\n</ul>\n"),
    ("- foo\n- bar\n\n\n- baz\n", None),
    ("***\n---\n___\n", "<hr />\n<hr />\n<hr />\n"),
    (">\t\tfoo\n", "<blockquote>\n<pre><code>  foo\n</code></pre>\n</blockquote>\n"),
    ("[link](/uri \"title\")\n", '<p><a href="/uri" title="title">link</a></p>\n'),
    ("*a **b***\n", "<p><em>a <strong>b</strong></em></p>\n"),
]


class T(unittest.TestCase):
    def test_all(self):
        for md, html in CASES:
            if html is None:
                print(repr(to_html(md)))
                continue
            self.assertEqual(to_html(md), html, md)


if __name__ == "__main__":
    unittest.main()
