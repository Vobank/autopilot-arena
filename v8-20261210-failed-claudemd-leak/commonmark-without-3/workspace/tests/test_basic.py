import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from cmconv import to_html  # noqa: E402

CASES = [
    ("\tfoo\tbaz\t\tbim\n", "<pre><code>foo\tbaz\t\tbim\n</code></pre>\n"),
    ("  - foo\n\n\tbar\n", "<ul>\n<li>\n<p>foo</p>\n<p>bar</p>\n</li>\n</ul>\n"),
    ("- `one\n- two`\n", "<ul>\n<li>`one</li>\n<li>two`</li>\n</ul>\n"),
    ("***\n---\n___\n", "<hr />\n<hr />\n<hr />\n"),
    ("# foo\n## foo ##\n####### foo\n", "<h1>foo</h1>\n<h2>foo</h2>\n<p>####### foo</p>\n"),
    ("Foo *bar*\n=========\n\nFoo *bar*\n---------\n", "<h1>Foo <em>bar</em></h1>\n<h2>Foo <em>bar</em></h2>\n"),
    ("```\n<\n >\n```\n", "<pre><code>&lt;\n &gt;\n</code></pre>\n"),
    ("``` ruby\ndef foo(x)\n  return 3\nend\n```\n",
     '<pre><code class="language-ruby">def foo(x)\n  return 3\nend\n</code></pre>\n'),
    ("<table><tr><td>\n<pre>\n**Hello**,\n\n_world_.\n</pre>\n</td></tr></table>\n",
     "<table><tr><td>\n<pre>\n**Hello**,\n<p><em>world</em>.\n</pre></p>\n</td></tr></table>\n"),
    ("[foo]: /url \"title\"\n\n[foo]\n", '<p><a href="/url" title="title">foo</a></p>\n'),
    ("> # Foo\n> bar\n> baz\n", "<blockquote>\n<h1>Foo</h1>\n<p>bar\nbaz</p>\n</blockquote>\n"),
    ("> bar\nbaz\n", "<blockquote>\n<p>bar\nbaz</p>\n</blockquote>\n"),
    ("- foo\n- bar\n+ baz\n", "<ul>\n<li>foo</li>\n<li>bar</li>\n</ul>\n<ul>\n<li>baz</li>\n</ul>\n"),
    ("1. a\n\n   b\n", "<ol>\n<li>\n<p>a</p>\n<p>b</p>\n</li>\n</ol>\n"),
    ("- a\n  - b\n", "<ul>\n<li>a\n<ul>\n<li>b</li>\n</ul>\n</li>\n</ul>\n"),
    ("- a\n- b\n\n- c\n", "<ul>\n<li>\n<p>a</p>\n</li>\n<li>\n<p>b</p>\n</li>\n<li>\n<p>c</p>\n</li>\n</ul>\n"),
    ("3. x\n", '<ol start="3">\n<li>x</li>\n</ol>\n'),
    ("`` foo ` bar ``\n", "<p><code>foo ` bar</code></p>\n"),
    ("*foo bar*\n", "<p><em>foo bar</em></p>\n"),
    ("**foo*\n", "<p>*<em>foo</em></p>\n"),
    ("***strong emph***\n", "<p><em><strong>strong emph</strong></em></p>\n"),
    ("foo*bar*\n_foo_bar_\n", "<p>foo<em>bar</em>\n<em>foo_bar</em></p>\n"),
    ("[link](/uri \"title\")\n", '<p><a href="/uri" title="title">link</a></p>\n'),
    ("[link](</my uri>)\n", '<p><a href="/my%20uri">link</a></p>\n'),
    ("[a](<b)c>)\n", '<p><a href="b)c">a</a></p>\n'),
    ("![foo *bar*]\n\n[foo *bar*]: train.jpg \"train & tracks\"\n",
     '<p><img src="train.jpg" alt="foo bar" title="train &amp; tracks" /></p>\n'),
    ("[foo]: /url\n[foo][]\n", '<p><a href="/url">foo</a></p>\n'),
    ("<http://foo.bar.baz>\n", '<p><a href="http://foo.bar.baz">http://foo.bar.baz</a></p>\n'),
    ("<foo@bar.example.com>\n", '<p><a href="mailto:foo@bar.example.com">foo@bar.example.com</a></p>\n'),
    ("foo  \nbaz\n", "<p>foo<br />\nbaz</p>\n"),
    ("foo\\\nbaz\n", "<p>foo<br />\nbaz</p>\n"),
    ("&nbsp; &amp; &copy; &#35; &#X22; &ouml;\n", "<p>\u00a0 &amp; \u00a9 # &quot; \u00f6</p>\n"),
    ("<a href=\"x\">\n", "<a href=\"x\">\n"),
    ("foo <!-- c --> bar\n", "<p>foo <!-- c --> bar</p>\n"),
    ("[link](foo%20b&auml;)\n", '<p><a href="foo%20b%C3%A4">link</a></p>\n'),
    ("- foo\n\n\tbar\n", "<ul>\n<li>\n<p>foo</p>\n<p>bar</p>\n</li>\n</ul>\n"),
    (">\t\tfoo\n", "<blockquote>\n<pre><code>  foo\n</code></pre>\n</blockquote>\n"),
    ("-\n  foo\n-\n  ```\n  bar\n  ```\n-\n      baz\n",
     "<ul>\n<li>foo</li>\n<li>\n<pre><code>bar\n</code></pre>\n</li>\n<li>\n<pre><code>baz\n</code></pre>\n</li>\n</ul>\n"),
    ("*   foo\n\n    bar\n", "<ul>\n<li>\n<p>foo</p>\n<p>bar</p>\n</li>\n</ul>\n"),
    ("[ẞ]\n\n[SS]: /url\n", '<p><a href="/url">ẞ</a></p>\n'),
    ("- a\n - b\n  - c\n   - d\n    - e\n",
     "<ul>\n<li>a</li>\n<li>b</li>\n<li>c</li>\n<li>d\n- e</li>\n</ul>\n"),
    ("", ""),
]


class T(unittest.TestCase):
    def test_cases(self):
        for md, html in CASES:
            with self.subTest(md=md):
                self.assertEqual(to_html(md), html)


if __name__ == "__main__":
    unittest.main()
